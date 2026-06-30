"""
core/stt_engine.py
==================
Speech-to-Text Engine powered by faster-whisper (default tiny.en, fallback from base.en).
Features:
  - WebRTC VAD Mode 3 (aggressive) for speech detection
  - Two-tier energy gate (200 quiet / 300 during TTS) to reject echo
  - Barge-in interrupt during TTS playback
  - Post-SPEAKING grace period for room echo decay
  - Audio pre-processing: RMS normalization + Butterworth 2nd-order bandpass (300-3400 Hz)
  - Sanity checks with whitelist for short valid responses
  - Max utterance duration guard (30s default)
  - Silence timeout auto-prompt (3s)
  - DEBUG mode (STT_DEBUG=1) for per-frame RMS/VAD/state + latency tracking
"""

import asyncio
import concurrent.futures
import logging
import os
import queue
import struct
import time
import numpy as np
import pyaudio
import webrtcvad
import psutil
from faster_whisper import WhisperModel
from scipy.signal import butter, sosfilt

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

WHITELIST = frozenset({"ok", "yes", "no", "hi", "sure", "fine", "okay", "yeah", "yep"})


def _set_hf_hub_offline(offline: bool) -> None:
    """Toggle huggingface_hub's module-level offline constant (not just env var)."""
    try:
        import huggingface_hub.constants as hc
        hc.HF_HUB_OFFLINE = offline
    except ImportError:
        pass


class STTEngine:
    def __init__(self, model_size: str | None = None, app_state_callback=None):
        """
        app_state_callback: callable that returns the current app state (e.g. "SPEAKING", "THINKING", "IDLE")
        model_size: override for the Whisper model size (default from .env WHISPER_MODEL or "tiny.en")
        """
        logger.info("Initializing local STT engine (faster-whisper)...")
        
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "tiny.en")
        self.model = None  # Loaded lazily in _init_whisper() on the async loop thread
        self.model_ready = False
        
        self.vad = webrtcvad.Vad(3)  # Aggressiveness mode 3 (most aggressive, best for noisy laptop mics)
        self.pyaudio_instance = pyaudio.PyAudio()
        self.app_state_callback = app_state_callback
        
        # Audio constants
        self.sample_rate = 16000
        self.frame_duration_ms = 30  # ms
        self.frame_size = int(self.sample_rate * self.frame_duration_ms / 1000)  # 480 samples
        self.chunk_bytes = self.frame_size * 2  # 16-bit audio = 2 bytes per sample (960 bytes)
        
        # Max utterance duration guard (env override, default 30s)
        self.max_utterance_seconds = float(os.getenv("MAX_UTTERANCE_SECONDS", "30"))
        
        # Dynamic DEBUG logging (STT_DEBUG=1 in .env)
        self.debug = os.getenv("STT_DEBUG", "0") == "1"
        
        # Dedicated thread pool (httpx/httpcore may shut down the loop's default executor)
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")

        self.is_running = False
        self.audio_queue = queue.Queue()
        self.stream = None
        self.interrupted_callback = None
        self.speech_callback = None  # Called when transcription is ready
        self.speech_start_callback = None  # Called when user starts speaking
        self.silence_timeout_callback = None  # Called when user is silent for 3s during LISTENING

    async def _load_model(self, model_size: str) -> None:
        """Load a Whisper model with backup: offline first, then online if uncached, then OOM fallback."""
        # Try offline first (fast path for cached models)
        os.environ["HF_HUB_OFFLINE"] = "1"
        _set_hf_hub_offline(True)
        try:
            self.model = await asyncio.get_running_loop().run_in_executor(
                self._executor,
                lambda: WhisperModel(model_size, device="cpu", compute_type="int8")
            )
            return
        except MemoryError:
            raise  # let caller handle OOM
        except Exception:
            pass  # likely not cached — retry online

        # Retry online (download if not cached)
        os.environ["HF_HUB_OFFLINE"] = "0"
        _set_hf_hub_offline(False)
        try:
            self.model = await asyncio.get_running_loop().run_in_executor(
                self._executor,
                lambda: WhisperModel(model_size, device="cpu", compute_type="int8")
            )
        except MemoryError:
            raise
        except Exception as e:
            raise RuntimeError(f"Failed to load {model_size}") from e

    async def _init_whisper(self):
        """Load the Whisper model on a background thread (off the UI thread)."""
        if self.model_ready:
            return
        logger.info("STT: Loading Whisper model in background...")
        try:
            await self._load_model(self.model_size)
            self.model_ready = True
            logger.info("STT: Whisper model loaded (%s).", self.model_size)
        except MemoryError:
            logger.warning("STT: OOM loading %s — falling back to tiny.en", self.model_size)
            self.model_size = "tiny.en"
            try:
                await self._load_model(self.model_size)
                self.model_ready = True
                logger.info("STT: Whisper model loaded (tiny.en fallback).")
            except Exception as e:
                logger.error("STT: Failed to load fallback model: %s", e, exc_info=True)
        except Exception as e:
            logger.error("STT: Failed to load Whisper model: %s", e, exc_info=True)

    def set_interrupted_callback(self, callback):
        self.interrupted_callback = callback

    def set_speech_callback(self, callback):
        self.speech_callback = callback

    def set_speech_start_callback(self, callback):
        self.speech_start_callback = callback

    def set_silence_timeout_callback(self, callback):
        self.silence_timeout_callback = callback

    def _audio_callback(self, in_data, frame_count, time_info, status):
        """Callback from PyAudio thread. Pushes raw frames to queue."""
        if self.is_running:
            self.audio_queue.put(in_data)
        return (None, pyaudio.paContinue)

    async def run(self):
        """
        Main loop managing recording, VAD detection, speech barge-in, and transcription.
        """
        self.is_running = True
        
        # Load Whisper model in thread pool with timeout so mic starts even if download stalls
        try:
            await asyncio.wait_for(self._init_whisper(), timeout=30.0)
        except asyncio.TimeoutError:
            logger.error("STT: Whisper model load timed out (>30s). Mic will start but transcription will fail.")

        # Log audio device info
        try:
            info = self.pyaudio_instance.get_default_input_device_info()
            logger.info("STT input device: %s (channels=%d, rate=%d)",
                        info["name"], info["maxInputChannels"], int(info["defaultSampleRate"]))
        except Exception as e:
            logger.warning("Could not query default input device: %s", e)
        
        # Start PyAudio non-blocking stream
        self.stream = self.pyaudio_instance.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.sample_rate,
            input=True,
            stream_callback=self._audio_callback,
            frames_per_buffer=self.frame_size
        )
        self.stream.start_stream()
        logger.info("Microphone listener started.")

        # ── helpers ──────────────────────────────────────────────────
        def _rms(raw_frame: bytes) -> float:
            """Root-mean-square of a 16-bit mono PCM frame."""
            samples = struct.unpack_from("<" + "h" * (len(raw_frame) // 2), raw_frame)
            sq = sum(s * s for s in samples) / len(samples)
            return sq ** 0.5

        # ── thresholds ───────────────────────────────────────────────
        speech_frames_threshold = 10        # ~300ms to start recording
        silence_frames_threshold = 30       # ~900ms to end recording
        barge_in_threshold = 12             # ~360ms sustained speech to trigger interrupt
        interrupt_cooldown_frames = 40      # ~1.2s cooldown after interrupt
        energy_threshold = 200              # RMS floor — raised from 50 to reject background noise; VAD handles speech vs silence
        grace_after_speak_frames = 17       # ~500ms grace after SPEAKING ends (echo decay)
        silence_timeout_frames = 100        # ~3s silence before auto-prompt

        # ── diagnostic counters ───────────────────────────────────────
        frame_count = 0
        max_rms = 0
        rms_log_interval = 100              # log every 100 frames (~3s)

        # ── state ────────────────────────────────────────────────────
        speaking_streak = 0
        silence_streak = 0
        is_user_speaking = False
        recorded_audio_buffer = []
        interrupt_cooldown = 0
        grace_after_speak = 0
        previous_state = "IDLE"
        silence_timeout_counter = 0

        while self.is_running:
            # CPU protection
            cpu_usage = psutil.cpu_percent()
            await asyncio.sleep(0.05 if cpu_usage > 90.0 else 0.01)

            # Pull all available audio frames from queue
            frames_to_process = []
            while not self.audio_queue.empty():
                try:
                    frames_to_process.append(self.audio_queue.get_nowait())
                except queue.Empty:
                    break

            # Diagnostic: log if no frames arrived
            if not frames_to_process and frame_count > 0 and frame_count % (rms_log_interval * 2) == 0:
                logger.warning("STT diag: No frames in queue for %d frames (mic may be stalled)", frame_count)

            for frame in frames_to_process:
                if len(frame) != self.chunk_bytes:
                    continue

                # ── state tracking (always runs, not gated by energy) ─
                current_state = "IDLE"
                if self.app_state_callback:
                    current_state = self.app_state_callback()

                # ── post-SPEAKING grace period ───────────────────────
                # Trigger on transition SPEAKING → anything else
                if previous_state == "SPEAKING" and current_state != "SPEAKING":
                    grace_after_speak = grace_after_speak_frames
                previous_state = current_state

                if grace_after_speak > 0:
                    grace_after_speak -= 1
                    continue

                # ── interrupt cooldown ───────────────────────────────
                if interrupt_cooldown > 0:
                    interrupt_cooldown -= 1
                    continue

                # ── energy gate ──────────────────────────────────────
                frame_rms = _rms(frame)
                frame_count += 1
                max_rms = max(max_rms, frame_rms)
                if frame_count % rms_log_interval == 0:
                    logger.info("STT diag: processed %d frames, max RMS=%.0f, state=%s, speaking_streak=%d, silence_streak=%d, grace=%d, cooldown=%d",
                                 frame_count, max_rms, current_state, speaking_streak, silence_streak,
                                 grace_after_speak, interrupt_cooldown)
                    max_rms = 0

                # Two-tier energy gate:
                #   - During SPEAKING: higher threshold (300) to reject TTS echo
                #   - Otherwise: low threshold (50) for maximum mic sensitivity on laptop mics
                effective_threshold = 300 if current_state == "SPEAKING" else energy_threshold

                is_quiet = frame_rms < effective_threshold

                if is_quiet:
                    speaking_streak = max(0, speaking_streak - 1)
                    silence_streak += 1
                    if not is_user_speaking:
                        continue
                else:
                    # ── VAD ──────────────────────────────────────────
                    is_speech = self.vad.is_speech(frame, self.sample_rate)

                    if self.debug:
                        logger.debug("STT: frame=%d RMS=%.0f VAD=%s state=%s speak=%d silent=%d grace=%d cooldown=%d",
                                     frame_count, frame_rms, is_speech, current_state, speaking_streak, silence_streak,
                                     grace_after_speak, interrupt_cooldown)

                    # ── barge-in (only during SPEAKING) ──────────────
                    if is_speech:
                        speaking_streak += 1
                        silence_streak = 0

                        if current_state == "SPEAKING":
                            if speaking_streak >= barge_in_threshold and self.interrupted_callback:
                                logger.info("STT: Barge-in detected during TTS.")
                                self.interrupted_callback()
                                interrupt_cooldown = interrupt_cooldown_frames
                    else:
                        silence_streak += 1
                        speaking_streak = max(0, speaking_streak - 1)

                    # While TTS is active, skip the recording state machine
                    if current_state == "SPEAKING":
                        continue

                    # ── silence timeout (3s auto-prompt) ────────────
                    # Fire when the user has been silent and listening for 3s
                    if is_speech:
                        silence_timeout_counter = 0
                    elif not is_user_speaking:
                        silence_timeout_counter += 1
                        if silence_timeout_counter >= silence_timeout_frames and self.silence_timeout_callback:
                            logger.info("STT: Silence timeout (3s) — triggering auto-prompt.")
                            self.silence_timeout_callback()
                            silence_timeout_counter = 0

                # ── recording state machine (runs for ALL frames) ────
                if not is_user_speaking:
                    if speaking_streak >= speech_frames_threshold:
                        is_user_speaking = True
                        speaking_streak = 0
                        silence_streak = 0
                        logger.info("STT: User speech start detected.")
                        if self.speech_start_callback:
                            self.speech_start_callback()
                        recorded_audio_buffer = [frame]
                else:
                    recorded_audio_buffer.append(frame)
                    if silence_streak >= silence_frames_threshold:
                        is_user_speaking = False
                        speaking_streak = 0
                        silence_streak = 0
                        logger.info("STT: User speech completion detected. Starting transcription...")
                        asyncio.create_task(self._process_transcription(recorded_audio_buffer))
                        recorded_audio_buffer = []

    async def _process_transcription(self, audio_frames):
        """
        Converts buffered PCM16 frames to Float32 and calls faster-whisper.
        Includes utterance duration guard, sanity checks, and latency logging.
        """
        if not audio_frames:
            return

        # ── utterance duration guard ────────────────────────────────
        audio_seconds = len(audio_frames) * self.frame_duration_ms / 1000.0
        if audio_seconds > self.max_utterance_seconds:
            logger.warning("STT: Utterance too long (%.1fs > %.0fs) — discarding.",
                           audio_seconds, self.max_utterance_seconds)
            if self.speech_callback:
                self.speech_callback("[Timeout: answer too long]")
            return

        # Combine raw bytes
        raw_pcm = b"".join(audio_frames)
        # Convert raw PCM16 bytes to float32 numpy array normalized to [-1.0, 1.0]
        audio_data = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
        # Apply pre-processing: RMS normalization + Butterworth bandpass
        audio_data = self._preprocess_audio(audio_data)

        try:
            # Run transcription in dedicated threadpool to keep asyncio responsive
            t0 = time.perf_counter()
            text = await asyncio.get_running_loop().run_in_executor(
                self._executor, self._transcribe, audio_data
            )
            latency = time.perf_counter() - t0
            if self.debug:
                logger.debug("STT: Transcribe latency=%.2fs duration=%.1fs", latency, audio_seconds)
            if latency > 1.5:
                logger.warning("STT: Transcription latency high (%.2fs)", latency)

            # ── sanity checks ───────────────────────────────────────
            cleaned_text = self._sanitize_transcription(text)
            if cleaned_text:
                logger.info("STT: '%s' (latency=%.2fs, duration=%.1fs)",
                            cleaned_text, latency, audio_seconds)
                self.speech_callback(cleaned_text)
            else:
                logger.debug("STT: Discarded transcription: '%s'", text.strip())
        except Exception as e:
            logger.error(f"STT Transcription failed: {e}")

    @staticmethod
    def _preprocess_audio(audio_data: np.ndarray, target_rms: float = 0.1) -> np.ndarray:
        """
        Normalise RMS to target_rms then apply 2nd-order Butterworth bandpass (300-3400 Hz)
        and spectral-gating noise suppression.
        Operates on float32 arrays in [-1.0, 1.0] at 16 kHz sample rate.
        """
        # ── RMS normalisation ──────────────────────────────────────────
        current_rms = np.sqrt(np.mean(audio_data ** 2))
        if current_rms > 1e-6:
            audio_data = audio_data * (target_rms / current_rms)
            audio_data = np.clip(audio_data, -1.0, 1.0)

        # ── Butterworth bandpass 300-3400 Hz (2nd order) ──────────────
        sos = butter(2, [300, 3400], btype="bandpass", fs=16000, output="sos")
        audio_data = sosfilt(sos, audio_data)

        # ── Spectral-gating noise suppression (optional) ──────────────
        try:
            import noisereduce as nr
            audio_data = nr.reduce_noise(
                y=audio_data, sr=16000,
                stationary=True,
                prop_decrease=0.8,
                n_fft=512,
                hop_length=128,
                n_jobs=1,
            ).astype(np.float32)
        except ImportError:
            pass

        return audio_data

    def _transcribe(self, audio_data: np.ndarray) -> str:
        segments, info = self.model.transcribe(
            audio_data,
            beam_size=5,
            language="en",
            condition_on_previous_text=False,   # stops hallucination loops
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=500,
                threshold=0.35
            ),
            compression_ratio_threshold=2.4,    # filter repetitive gibberish
            word_timestamps=False               # speed
        )
        return " ".join([seg.text for seg in segments])

    @staticmethod
    def _sanitize_transcription(text: str) -> str | None:
        """Sanity-check transcribed text. Returns cleaned text or None if garbage."""
        cleaned = text.strip()
        if not cleaned:
            return None

        lower = cleaned.lower()
        words = lower.split()

        # Single-word: whitelist match keeps it; short non-whitelist is garbage
        if len(words) == 1:
            if lower in WHITELIST:
                return cleaned
            if len(cleaned) <= 3:
                return None

        # Repetitive patterns (hallucination guard)
        if len(set(words)) < max(2, len(words) // 3):
            return None

        # Filler-only utterances
        if set(words) <= {"uh", "um", "hmm", "ah", "er", "like", "you", "know"}:
            return None

        return cleaned

    def stop(self):
        """Clean up audio stream and shut down STT engine."""
        self.is_running = False
        if self.stream:
            try:
                self.stream.stop_stream()
                self.stream.close()
            except Exception:
                pass
        self.pyaudio_instance.terminate()
        try:
            self._executor.shutdown(wait=False)
        except Exception:
            pass
        logger.info("STT Engine stopped.")
