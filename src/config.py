from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "si", "on")


@dataclass
class Config:
    ai_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"

    driver_name: str = "Piloto"
    engineer_name: str = "Ingeniero"
    engineer_style: str = "wec_pro"

    tts_voice: str = "es-ES-AlvaroNeural"
    tts_rate: str = "+6%"
    radio_effect: bool = True
    radio_volume: float = 1.25

    ptt_key: str = "v"
    ptt_joystick_index: int = -1
    ptt_joystick_button: int = 0

    lmu_rest_url: str = "http://localhost:6397"
    proactive_min_interval_sec: float = 14.0
    poll_hz: float = 2.0

    @classmethod
    def load(cls, env_path: str | Path | None = None) -> "Config":
        if env_path is not None:
            load_dotenv(env_path, override=True)
        else:
            load_dotenv(override=False)

        return cls(
            ai_provider=os.getenv("AI_PROVIDER", "gemini").strip().lower(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            ollama_url=os.getenv("OLLAMA_URL", "http://localhost:11434").strip().rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2:3b").strip(),
            driver_name=os.getenv("DRIVER_NAME", "Piloto").strip(),
            engineer_name=os.getenv("ENGINEER_NAME", "Ingeniero").strip(),
            engineer_style=os.getenv("ENGINEER_STYLE", "wec_pro").strip().lower(),
            tts_voice=os.getenv("TTS_VOICE", "es-ES-AlvaroNeural").strip(),
            tts_rate=os.getenv("TTS_RATE", "+6%").strip(),
            radio_effect=_env_bool("RADIO_EFFECT", True),
            radio_volume=float(os.getenv("RADIO_VOLUME", "0.85")),
            ptt_key=os.getenv("PTT_KEY", "v").strip().lower(),
            ptt_joystick_index=int(os.getenv("PTT_JOYSTICK_INDEX", "-1")),
            ptt_joystick_button=int(os.getenv("PTT_JOYSTICK_BUTTON", "0")),
            lmu_rest_url=os.getenv("LMU_REST_URL", "http://localhost:6397").strip().rstrip("/"),
            proactive_min_interval_sec=float(os.getenv("PROACTIVE_MIN_INTERVAL_SEC", "14")),
        )
