"""Free Neural TTS (Edge TTS) with optional Pit-Wall Radio DSP effect and priority queue."""
from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from typing import Callable, Optional

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

from src.models import EventPriority

logger = logging.getLogger(__name__)

SAMPLE_RATE = 24000


def apply_radio_effect(samples_f32: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Apply a realistic motorsport pit-wall radio filter (320-3400Hz bandpass + soft clip + squelch beeps)."""
    if samples_f32.size == 0:
        return samples_f32

    # 1. FFT bandpass filter (220 Hz - 4200 Hz for clear, loud pit-wall voice)
    n = samples_f32.size
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    spectrum = np.fft.rfft(samples_f32)
    mask = (freqs >= 220.0) & (freqs <= 4200.0)
    # Gentle roll-off at edges
    spectrum *= mask.astype(np.float32)
    filtered = np.fft.irfft(spectrum, n=n).astype(np.float32)

    # 2. Clean normalization + gentle punch so voice cuts through engine audio without static
    peak = float(np.max(np.abs(filtered))) + 1e-6
    normalized = filtered / peak
    voice_radio = np.clip(np.tanh(normalized * 1.6).astype(np.float32) * 0.95, -0.98, 0.98)

    # 3. Short pit-radio open & close squelch beep (no background hiss)
    beep_open = _make_radio_beep(sample_rate, freq=1480.0, duration_s=0.045, amp=0.18)
    beep_close = _make_radio_beep(sample_rate, freq=1180.0, duration_s=0.040, amp=0.14)
    silence = np.zeros(int(sample_rate * 0.03), dtype=np.float32)

    return np.concatenate([beep_open, silence, voice_radio, silence, beep_close])


def _make_radio_beep(sample_rate: int, freq: float, duration_s: float, amp: float) -> np.ndarray:
    t = np.linspace(0.0, duration_s, int(sample_rate * duration_s), endpoint=False, dtype=np.float32)
    env = np.hanning(t.size).astype(np.float32)
    return (np.sin(2.0 * np.pi * freq * t) * env * amp).astype(np.float32)


async def _synthesize_edge_tts_mp3(text: str, voice: str, rate: str) -> bytes:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def decode_mp3_to_float32(mp3_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=sample_rate,
    )
    pcm = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32) / 32768.0
    return pcm


class RadioSpeaker:
    """Non-blocking priority audio speaker for the AI Race Engineer."""

    def __init__(
        self,
        voice: str = "es-ES-AlvaroNeural",
        rate: str = "+6%",
        radio_effect: bool = True,
        volume: float = 0.85,
        on_speak: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.voice = voice
        self.rate = rate
        self.radio_effect = radio_effect
        self.volume = max(0.05, min(2.0, volume))
        self.on_speak = on_speak

        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._seq = 0
        self._stop_event = threading.Event()
        self._muted_for_ptt = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker, daemon=True, name="radio-tts-speaker")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._queue.put((0, 0, None))
        try:
            sd.stop()
        except Exception:
            pass

    def set_ptt_active(self, active: bool) -> None:
        """Pause/stop radio playback while the driver holds Push-to-Talk."""
        if active:
            self._muted_for_ptt.set()
            try:
                sd.stop()
            except Exception:
                pass
        else:
            self._muted_for_ptt.clear()

    def speak(self, text: str, priority: EventPriority = EventPriority.NORMAL) -> None:
        if not text or not text.strip():
            return
        self._seq += 1
        # Negative priority so higher EventPriority plays first
        self._queue.put((-int(priority), self._seq, text.strip()))

    def speak_blocking(self, text: str) -> None:
        """Synthesize and play synchronously (useful for --test-radio)."""
        audio = self._render_audio(text)
        if audio is not None:
            sd.play(audio, samplerate=SAMPLE_RATE, blocking=True)

    def _render_audio(self, text: str) -> Optional[np.ndarray]:
        try:
            mp3_bytes = asyncio.run(_synthesize_edge_tts_mp3(text, self.voice, self.rate))
            if not mp3_bytes:
                return None
            samples = decode_mp3_to_float32(mp3_bytes, sample_rate=SAMPLE_RATE)
            if self.radio_effect:
                samples = apply_radio_effect(samples, sample_rate=SAMPLE_RATE)
            return np.clip(samples * self.volume, -1.0, 1.0)
        except Exception as exc:
            logger.error("Error sintetizando voz TTS: %s", exc)
            return None

    def _worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                _, _, text = self._queue.get(timeout=0.3)
            except queue.Empty:
                continue

            if text is None or self._stop_event.is_set():
                break

            # Wait briefly if driver is actively talking on PTT
            while self._muted_for_ptt.is_set() and not self._stop_event.is_set():
                time.sleep(0.05)

            audio = self._render_audio(text)
            if audio is None:
                continue

            if self.on_speak:
                try:
                    self.on_speak(text)
                except Exception:
                    pass

            try:
                sd.play(audio, samplerate=SAMPLE_RATE, blocking=True)
            except Exception as exc:
                logger.error("Error reproduciendo audio: %s", exc)
