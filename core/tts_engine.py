"""
core/tts_engine.py
==================
TTS Engine wrapper for RHASSPY Piper (local offline TTS engine).
Uses asyncio.Lock to serialize speak calls so that rapid interrupts
never cause concurrent subprocess pipe access.
"""

import asyncio
import concurrent.futures
import logging
import os
import pyaudio
from pathlib import Path

logger = logging.getLogger(__name__)


class TTSEngine:
    def __init__(self, piper_path: str = None, model_path: str = None, error_callback=None):
        base_dir = Path(__file__).parent.parent
        self.piper_path = piper_path or str(base_dir / "data" / "piper" / "piper.exe")
        self.model_path = model_path or str(base_dir / "data" / "piper" / "en_US-lessac-medium.onnx")
        self.error_callback = error_callback

        self.pyaudio_instance = pyaudio.PyAudio()
        self.audio_rate = 22050

        # Serialise all speak() calls so two coroutines never touch Piper pipes concurrently
        self._lock = asyncio.Lock()
        # Reference to the currently-running _do_speak task
        self._speak_task = None

        # Dedicated thread pool for PyAudio writes (httpx/httpcore may shut down the loop's default executor)
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")

        # Shared state — mutated by both speak() and stop()
        self._out_stream = None
        self._current_proc = None
        self._stopped = False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _open_stream(self):
        self._close_stream()
        try:
            info = self.pyaudio_instance.get_default_output_device_info()
            logger.debug("TTS output device: %s (channels=%d, rate=%d)",
                         info["name"], info["maxOutputChannels"], int(info["defaultSampleRate"]))
        except Exception:
            pass
        self._out_stream = self.pyaudio_instance.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.audio_rate,
            output=True,
            frames_per_buffer=8192,  # larger buffer prevents underruns
        )

    def _close_stream(self):
        s = self._out_stream
        self._out_stream = None
        if s:
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass

    def _kill_proc(self):
        p = self._current_proc
        self._current_proc = None
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def _safe_write(self, data: bytes):
        s = self._out_stream
        if s:
            try:
                s.write(data)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def is_piper_ready(self) -> bool:
        return os.path.exists(self.piper_path) and os.path.exists(self.model_path)

    async def speak(self, text: str):
        """Serialised entry-point — only one speak runs at a time."""
        text = text.strip()
        if not text or not self.is_piper_ready():
            return

        try:
            async with self._lock:
                self._stopped = False
                await asyncio.wait_for(self._do_speak(text), timeout=30.0)
        except asyncio.TimeoutError:
            logger.error("TTS speak() timed out after 30s")
            self.stop()
            if self.error_callback:
                self.error_callback("TTS timed out")
        except Exception as e:
            logger.error("TTS speak() error: %s", e, exc_info=True)
            if self.error_callback:
                self.error_callback(f"TTS failed: {e}")

    async def _do_speak(self, text: str):
        """Inner implementation — protected by _lock."""
        proc = None
        try:
            self._open_stream()

            proc = await asyncio.create_subprocess_exec(
                self.piper_path,
                "--model", self.model_path,
                "--output_raw",
                "--sentence_silence", "0.1",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._current_proc = proc

            # Feed text via stdin
            proc.stdin.write((text + "\n").encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()

            # Stream PCM → PyAudio
            loop = asyncio.get_running_loop()

            # Pre-fill buffer with ~500ms of audio before starting playback
            prebuffer = b""
            while len(prebuffer) < 22050:  # 1s of audio at 22050 Hz 16-bit
                chunk = await asyncio.wait_for(proc.stdout.read(8192), timeout=5.0)
                if not chunk:
                    break
                prebuffer += chunk
            if prebuffer:
                await loop.run_in_executor(self._executor, self._safe_write, prebuffer)

            # Stream remaining PCM
            while not self._stopped:
                data = await asyncio.wait_for(proc.stdout.read(16384), timeout=10.0)
                if not data:
                    break
                await loop.run_in_executor(self._executor, self._safe_write, data)

        except asyncio.CancelledError:
            self._stopped = True
            raise

        except Exception as e:
            logger.error("TTS speak() error: %s", e, exc_info=True)
            if self.error_callback:
                self.error_callback(f"TTS failed: {e}")

        finally:
            self._current_proc = None
            if proc is not None:
                try:
                    stderr = await asyncio.wait_for(proc.stderr.read(), timeout=1.0)
                    if stderr:
                        logger.debug("Piper stderr: %s", stderr.decode(errors="ignore").strip())
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self._close_stream()

    def stop(self):
        """Thread-safe — kills the current Piper process and closes audio."""
        self._stopped = True
        self._kill_proc()
        self._close_stream()

    def close(self):
        self.stop()
        try:
            self.pyaudio_instance.terminate()
        except Exception:
            pass
        try:
            self._executor.shutdown(wait=False)
        except Exception:
            pass
        logger.info("TTS Engine shut down.")
