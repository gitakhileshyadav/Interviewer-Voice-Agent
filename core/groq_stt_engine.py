"""
core/groq_stt_engine.py
=======================
Speech-to-Text Engine powered by Groq's Whisper API.
Replaces local faster-whisper with cloud Groq API calls to save CPU/memory.

Features:
  - WebRTC VAD Mode 3 (aggressive) for speech detection
  - Two-tier energy gate (200 quiet / 300 during TTS) to reject echo
  - Barge-in interrupt during TTS playback
  - Post-SPEAKING grace period for room echo decay
  - Max utterance duration guard (30s default)
  - Silence timeout auto-prompt (3s)
  - Sanity checks (whitelist, repetition guard, filler rejection)
  - Errors surfaced via callback (shows as system message in UI)
"""

from __future__ import annotations
import asyncio
import concurrent.futures
import io
import logging
import os
import queue
import struct
import time
import wave

import httpx
import numpy as np
import pyaudio
import psutil
import webrtcvad

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

WHITELIST = frozenset({"ok", "yes", "no", "hi", "sure", "fine", "okay", "yeah", "yep"})

GROQ_API_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class GroqSTTEngine:
    def __init__(self, app_state_callback=None, error_callback=None):
        """
        app_state_callback: callable that returns the current app state (e.g. "SPEAKING", "THINKING")
        error_callback: callable(str) to surface errors (e.g. system messages in UI)
        """
        logger.info("Initializing Groq STT engine...")

        api_key = os.getenv("GROQ_API_KEY") or os.getenv("Groq_Voice_api", "").strip().strip('"')
        if not api_key:
            raise RuntimeError("No Groq API key found (GROQ_API_KEY or Groq_Voice_api in .env)")
        self.api_key = api_key
        self.model = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")

        self.vad = webrtcvad.Vad(3)
        self.pyaudio_instance = pyaudio.PyAudio()
        self.app_state_callback = app_state_callback
        self.error_callback = error_callback

        self.sample_rate = 16000
        self.frame_duration_ms = 30
        self.frame_size = int(self.sample_rate * self.frame_duration_ms / 1000)
        self.chunk_bytes = self.frame_size * 2

        self.max_utterance_seconds = float(os.getenv("MAX_UTTERANCE_SECONDS", "30"))
        self.debug = os.getenv("STT_DEBUG", "0") == "1"

        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
        self._http = httpx.Client(timeout=25.0, follow_redirects=True)

        self.is_running = False
        self.mic_active = False
        self.audio_queue = queue.Queue()
        self.stream = None
        self.interrupted_callback = None
        self.speech_callback = None
        self.speech_start_callback = None
        self.silence_timeout_callback = None

        self.model_ready = True
        logger.info("Groq STT engine ready (model=%s).", self.model)

    def set_interrupted_callback(self, callback):
        self.interrupted_callback = callback

    def set_speech_callback(self, callback):
        self.speech_callback = callback

    def set_speech_start_callback(self, callback):
        self.speech_start_callback = callback

    def set_silence_timeout_callback(self, callback):
        self.silence_timeout_callback = callback

    def _audio_callback(self, in_data, frame_count, time_info, status):
        if self.is_running:
            self.audio_queue.put(in_data)
        return (None, pyaudio.paContinue)

    def _open_mic(self):
        """Open and start the PyAudio input stream."""
        if self.stream is not None:
            return
        try:
            info = self.pyaudio_instance.get_default_input_device_info()
            logger.info("STT input device: %s (channels=%d, rate=%d)",
                        info["name"], info["maxInputChannels"], int(info["defaultSampleRate"]))
        except Exception as e:
            logger.warning("Could not query default input device: %s", e)

        self.stream = self.pyaudio_instance.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.sample_rate,
            input=True,
            stream_callback=self._audio_callback,
            frames_per_buffer=self.frame_size,
        )
        self.stream.start_stream()
        logger.info("Microphone opened.")

    def _close_mic(self):
        """Close the PyAudio input stream without terminating the instance."""
        if self.stream is None:
            return
        try:
            self.stream.stop_stream()
            self.stream.close()
        except Exception:
            pass
        self.stream = None
        # Drain any buffered audio from a prior session
        while not self.audio_queue.empty():
            try:
                self.audio_queue.get_nowait()
            except queue.Empty:
                break
        logger.info("Microphone closed.")

    def resume(self):
        """Activate the microphone — opens the audio stream and starts capturing."""
        if self.mic_active:
            return
        self._open_mic()
        self.mic_active = True
        logger.info("Microphone activated (mic_active=True).")

    def pause(self):
        """Deactivate the microphone — closes the stream and stops capturing."""
        if not self.mic_active:
            return
        self.mic_active = False
        self._close_mic()
        logger.info("Microphone deactivated (mic_active=False).")

    async def run(self):
        self.is_running = True
        # Mic starts inactive — call resume() to open the stream.
        logger.info("STT VAD loop started (mic inactive by default).")

        def _rms(raw_frame: bytes) -> float:
            samples = struct.unpack_from("<" + "h" * (len(raw_frame) // 2), raw_frame)
            sq = sum(s * s for s in samples) / len(samples)
            return sq ** 0.5

        speech_frames_threshold = 10
        silence_frames_threshold = 30
        barge_in_threshold = 12
        interrupt_cooldown_frames = 40
        energy_threshold = 200
        grace_after_speak_frames = 17
        silence_timeout_frames = 100

        frame_count = 0
        max_rms = 0
        rms_log_interval = 100

        speaking_streak = 0
        silence_streak = 0
        is_user_speaking = False
        recorded_audio_buffer: list[bytes] = []
        interrupt_cooldown = 0
        grace_after_speak = 0
        previous_state = "IDLE"
        silence_timeout_counter = 0

        while self.is_running:
            cpu_usage = psutil.cpu_percent()
            await asyncio.sleep(0.05 if cpu_usage > 90.0 else 0.01)

            frames_to_process = []
            while not self.audio_queue.empty():
                try:
                    frames_to_process.append(self.audio_queue.get_nowait())
                except queue.Empty:
                    break

            if not frames_to_process and not self.mic_active:
                await asyncio.sleep(0.05)
                continue

            if not frames_to_process and frame_count > 0 and frame_count % (rms_log_interval * 2) == 0:
                if self.mic_active:
                    logger.warning("STT diag: No frames in queue for %d frames (mic may be stalled)", frame_count)

            for frame in frames_to_process:
                if len(frame) != self.chunk_bytes:
                    continue

                current_state = "IDLE"
                if self.app_state_callback:
                    current_state = self.app_state_callback()

                if previous_state == "SPEAKING" and current_state != "SPEAKING":
                    grace_after_speak = grace_after_speak_frames
                previous_state = current_state

                if grace_after_speak > 0:
                    grace_after_speak -= 1
                    continue

                if interrupt_cooldown > 0:
                    interrupt_cooldown -= 1
                    continue

                frame_rms = _rms(frame)
                frame_count += 1
                max_rms = max(max_rms, frame_rms)
                if frame_count % rms_log_interval == 0:
                    logger.info("STT diag: processed %d frames, max RMS=%.0f, state=%s, speak=%d, silent=%d, grace=%d, cooldown=%d",
                                frame_count, max_rms, current_state, speaking_streak, silence_streak,
                                grace_after_speak, interrupt_cooldown)
                    max_rms = 0

                effective_threshold = 300 if current_state == "SPEAKING" else energy_threshold
                is_quiet = frame_rms < effective_threshold

                if is_quiet:
                    speaking_streak = max(0, speaking_streak - 1)
                    silence_streak += 1
                    if not is_user_speaking:
                        continue
                else:
                    is_speech = self.vad.is_speech(frame, self.sample_rate)

                    if self.debug:
                        logger.debug("STT: frame=%d RMS=%.0f VAD=%s state=%s speak=%d silent=%d",
                                     frame_count, frame_rms, is_speech, current_state, speaking_streak, silence_streak)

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

                    if current_state == "SPEAKING":
                        continue

                    if is_speech:
                        silence_timeout_counter = 0
                    elif not is_user_speaking:
                        silence_timeout_counter += 1
                        if silence_timeout_counter >= silence_timeout_frames and self.silence_timeout_callback:
                            logger.info("STT: Silence timeout (3s) — triggering auto-prompt.")
                            self.silence_timeout_callback()
                            silence_timeout_counter = 0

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

    async def _process_transcription(self, audio_frames: list[bytes]):
        if not audio_frames:
            return

        audio_seconds = len(audio_frames) * self.frame_duration_ms / 1000.0
        if audio_seconds > self.max_utterance_seconds:
            logger.warning("STT: Utterance too long (%.1fs > %.0fs) — discarding.",
                           audio_seconds, self.max_utterance_seconds)
            if self.speech_callback:
                self.speech_callback("[Timeout: answer too long]")
            return

        raw_pcm = b"".join(audio_frames)

        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(raw_pcm)
        wav_bytes = wav_buf.getvalue()

        try:
            t0 = time.perf_counter()
            text = await asyncio.get_running_loop().run_in_executor(
                self._executor, self._transcribe, wav_bytes
            )
            latency = time.perf_counter() - t0
            if latency > 1.5:
                logger.warning("STT: Groq transcription latency high (%.2fs)", latency)

            cleaned_text = self._sanitize_transcription(text)
            if cleaned_text:
                logger.info("STT: '%s' (latency=%.2fs, duration=%.1fs)",
                            cleaned_text, latency, audio_seconds)
                self.speech_callback(cleaned_text)
            else:
                logger.debug("STT: Discarded transcription: '%s'", text.strip())
        except Exception as e:
            logger.error("STT: Groq transcription failed: %s", e, exc_info=True)
            if self.error_callback:
                self.error_callback(f"Groq STT failed: {e}")

    def _transcribe(self, wav_bytes: bytes) -> str:
        resp = self._http.post(
            GROQ_API_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            files={"file": ("audio.wav", wav_bytes, "audio/wav")},
            data={"model": self.model, "response_format": "json", "language": "en"},
        )
        if resp.status_code == 200:
            return resp.json().get("text", "")
        else:
            raise RuntimeError(f"Groq API HTTP {resp.status_code}: {resp.text[:200]}")

    @staticmethod
    def _sanitize_transcription(text: str) -> str | None:
        cleaned = text.strip()
        if not cleaned:
            return None

        lower = cleaned.lower()
        words = lower.split()

        if len(words) == 1:
            if lower in WHITELIST:
                return cleaned
            if len(cleaned) <= 3:
                return None

        if len(set(words)) < max(2, len(words) // 3):
            return None

        if set(words) <= {"uh", "um", "hmm", "ah", "er", "like", "you", "know"}:
            return None

        return cleaned

    def stop(self):
        self.is_running = False
        self.mic_active = False
        self._close_mic()
        self.pyaudio_instance.terminate()
        try:
            self._http.close()
            self._executor.shutdown(wait=False)
        except Exception:
            pass
        logger.info("Groq STT Engine stopped.")
