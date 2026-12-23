"""Push-to-Talk (PTT) microphone recorder supporting both global keyboard hotkeys and steering wheel buttons."""
from __future__ import annotations

import io
import logging
import threading
import time
import wave
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)

MIC_SAMPLE_RATE = 16000


def _pcm_to_wav_bytes(chunks: list[np.ndarray], sample_rate: int = MIC_SAMPLE_RATE) -> bytes:
    if not chunks:
        return b""
    audio = np.concatenate(chunks, axis=0)
    # Downsample to 16kHz if recorded at higher rate (keeps Gemini upload tiny and fast)
    if sample_rate > 16000 and audio.size > 0:
        step = max(1, int(round(sample_rate / 16000)))
        audio = audio[::step]
        sample_rate = sample_rate // step
    pcm16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class PushToTalkListener:
    """Listens for a keyboard key and/or steering wheel button and records microphone WAV while held."""

    def __init__(
        self,
        ptt_key: str = "v",
        joystick_index: int = -1,
        joystick_button: int = 0,
        on_state_change: Optional[Callable[[bool], None]] = None,
        on_audio_ready: Optional[Callable[[bytes], None]] = None,
    ) -> None:
        self.ptt_key = ptt_key.lower().strip()
        self.joystick_index = joystick_index
        self.joystick_button = joystick_button
        self.on_state_change = on_state_change
        self.on_audio_ready = on_audio_ready

        self._recording = False
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._stream: Optional[sd.InputStream] = None
        self._active_sample_rate: int = MIC_SAMPLE_RATE
        self._kb_listener = None
        self._joy_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._record_start_ts: float = 0.0
        self.last_error: Optional[str] = None

    def start(self) -> None:
        self._stop_event.clear()
        if self.joystick_index >= 0:
            # Skip global WH_KEYBOARD_LL hook when steering wheel PTT is active (prevents game input lag)
            self._joy_thread = threading.Thread(target=self._joystick_loop, daemon=True, name="ptt-joystick")
            self._joy_thread.start()
        else:
            self._start_keyboard_listener()

    def stop(self) -> None:
        self._stop_event.set()
        if self._kb_listener is not None:
            try:
                self._kb_listener.stop()
            except Exception:
                pass
        self._stop_recording(emit=False)

    def _matches_key(self, key) -> bool:
        try:
            if hasattr(key, "char") and key.char is not None:
                return key.char.lower() == self.ptt_key
            name = getattr(key, "name", "")
            return name.lower() == self.ptt_key
        except Exception:
            return False

    def _start_keyboard_listener(self) -> None:
        try:
            from pynput import keyboard

            def on_press(key):
                if self._matches_key(key):
                    self._start_recording()

            def on_release(key):
                if self._matches_key(key):
                    self._stop_recording(emit=True)

            self._kb_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            self._kb_listener.daemon = True
            self._kb_listener.start()
        except Exception as exc:
            logger.warning("No se pudo iniciar listener de teclado PTT: %s", exc)

    def _joystick_loop(self) -> None:
        """Read steering wheel button directly via Windows WinMM (joyGetPosEx).
        Zero pygame/SDL overhead and 100% reliable in background while LMU is fullscreen.
        """
        try:
            import ctypes

            class JOYINFOEX(ctypes.Structure):
                _fields_ = [
                    ("dwSize", ctypes.c_uint32),
                    ("dwFlags", ctypes.c_uint32),
                    ("dwXpos", ctypes.c_uint32),
                    ("dwYpos", ctypes.c_uint32),
                    ("dwZpos", ctypes.c_uint32),
                    ("dwRpos", ctypes.c_uint32),
                    ("dwUpos", ctypes.c_uint32),
                    ("dwVpos", ctypes.c_uint32),
                    ("dwButtons", ctypes.c_uint32),
                    ("dwButtonNumber", ctypes.c_uint32),
                    ("dwPOV", ctypes.c_uint32),
                    ("dwReserved1", ctypes.c_uint32),
                    ("dwReserved2", ctypes.c_uint32),
                ]

            winmm = ctypes.windll.winmm
            ji = JOYINFOEX()
            ji.dwSize = ctypes.sizeof(JOYINFOEX)
            ji.dwFlags = 0x80  # JOY_RETURNBUTTONS
            bitmask = 1 << self.joystick_button
            was_pressed = False

            while not self._stop_event.is_set():
                res = winmm.joyGetPosEx(self.joystick_index, ctypes.byref(ji))
                if res == 0:
                    pressed = bool(ji.dwButtons & bitmask)
                    if pressed and not was_pressed:
                        self._start_recording()
                    elif not pressed and was_pressed:
                        self._stop_recording(emit=True)
                    was_pressed = pressed
                time.sleep(0.04)
        except Exception as exc:
            self.last_error = f"Volante PTT: {exc}"
            logger.warning("Error en listener de volante/joystick PTT: %s", exc)

    def _start_recording(self) -> None:
        # Notify caller FIRST so TTS playback stops cleanly before opening Bluetooth/mic input
        with self._lock:
            if self._recording:
                return
            self._recording = True
            self._chunks = []
            self._record_start_ts = time.time()

        if self.on_state_change:
            self.on_state_change(True)
        time.sleep(0.04)

        def callback(indata, frames, time_info, status):
            if self._recording:
                self._chunks.append(indata.copy())

        # Try native default sample rate first (avoids Bluetooth/MME sample-rate errors), then 16kHz
        candidate_rates = [MIC_SAMPLE_RATE]
        try:
            in_dev = sd.query_devices(kind="input")
            def_sr = int(in_dev.get("default_samplerate", 0))
            if def_sr > 0 and def_sr not in candidate_rates:
                candidate_rates.insert(0, def_sr)
        except Exception:
            pass

        opened = False
        last_exc = None
        for sr in candidate_rates:
            try:
                stream = sd.InputStream(
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                    callback=callback,
                )
                stream.start()
                with self._lock:
                    self._stream = stream
                    self._active_sample_rate = sr
                self.last_error = None
                opened = True
                break
            except Exception as exc:
                last_exc = exc

        if not opened:
            self.last_error = f"Micrófono: {last_exc}"
            logger.error("No se pudo abrir el micrófono: %s", last_exc)
            with self._lock:
                self._recording = False
            if self.on_state_change:
                self.on_state_change(False)

    def _stop_recording(self, emit: bool = True) -> None:
        with self._lock:
            if not self._recording:
                return
            self._recording = False
            duration = time.time() - self._record_start_ts
            stream = self._stream
            self._stream = None
            chunks = self._chunks
            self._chunks = []
            sr = self._active_sample_rate

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if self.on_state_change:
            self.on_state_change(False)

        # Ignore accidental <0.3s taps
        if emit and duration >= 0.30 and chunks and self.on_audio_ready:
            wav_bytes = _pcm_to_wav_bytes(chunks, sample_rate=sr)
            if wav_bytes:
                threading.Thread(
                    target=self.on_audio_ready, args=(wav_bytes,), daemon=True, name="ptt-ai-reply"
                ).start()
