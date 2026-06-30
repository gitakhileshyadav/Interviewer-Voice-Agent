"""
core/filler.py
==============
Plays a short 300ms "breath/thinking" audio clip to mask network travel time
when contacting the Cloud Brain.
Includes dynamic generation of the sound if data/filler.wav is missing,
ensuring high out-of-the-box reliability.
"""

import os
import wave
import math
import random
import pyaudio
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

class FillerPlayer:
    def __init__(self, file_path: str = None):
        base_dir = Path(__file__).parent.parent
        self.file_path = file_path or str(base_dir / "data" / "filler.wav")
        self.pyaudio_instance = pyaudio.PyAudio()
        
        # Ensure the data directory exists
        os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        
        # Generate the breath sound if it doesn't exist
        if not os.path.exists(self.file_path):
            self._generate_default_breath_sound()

    def _generate_default_breath_sound(self):
        """
        Dynamically generates a 300ms soft white noise breath/exhale sound
        with fade-in/fade-out envelopes to prevent clipping.
        """
        logger.info("Generating default 300ms breath/filler sound...")
        sample_rate = 22050
        duration = 0.3  # 300ms
        num_samples = int(sample_rate * duration)
        
        # Create audio samples: soft white noise mixed with a very low-frequency hum
        audio_data = []
        for i in range(num_samples):
            t = i / sample_rate
            # Fade envelope (sine shaped)
            envelope = math.sin(math.pi * t / duration)
            
            # White noise element
            noise = random.uniform(-1.0, 1.0)
            
            # Very subtle low frequency hum (100 Hz) to add warmth
            hum = math.sin(2 * math.pi * 100 * t)
            
            # Mix noise and hum, scale volume down to make it a subtle exhale/breath
            sample = (noise * 0.15 + hum * 0.05) * envelope
            
            # Clamp sample to [-1.0, 1.0]
            sample = max(-1.0, min(1.0, sample))
            
            # Convert to 16-bit integer
            int_sample = int(sample * 32767)
            audio_data.append(int_sample)
            
        # Write to WAV file
        try:
            with wave.open(self.file_path, 'wb') as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit
                wav_file.setframerate(sample_rate)
                
                # Write sample bytes
                import struct
                packed_data = struct.pack(f"<{len(audio_data)}h", *audio_data)
                wav_file.writeframes(packed_data)
                logger.info(f"Generated default breath sound cached at: {self.file_path}")
        except Exception as e:
            logger.error(f"Failed to generate default breath sound: {e}")

    def play(self):
        """
        Plays the filler sound in a non-blocking/synchronous audio callback run,
        but since it is extremely short (300ms), we play it via an internal PyAudio stream.
        """
        try:
            if not os.path.exists(self.file_path):
                return
                
            wf = wave.open(self.file_path, 'rb')
            
            stream = self.pyaudio_instance.open(
                format=self.pyaudio_instance.get_format_from_width(wf.getsampwidth()),
                channels=wf.getnchannels(),
                rate=wf.getframerate(),
                output=True
            )
            
            data = wf.readframes(1024)
            while len(data) > 0:
                stream.write(data)
                data = wf.readframes(1024)
                
            stream.stop_stream()
            stream.close()
            wf.close()
            logger.info("Filler breath sound played.")
        except Exception as e:
            logger.error(f"Error playing filler sound: {e}")
            
    def close(self):
        self.pyaudio_instance.terminate()
