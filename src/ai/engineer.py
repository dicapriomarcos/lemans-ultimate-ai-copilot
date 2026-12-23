"""Dynamic AI Race Engineer powered by Gemini (Free Tier) or local Ollama.

Generates natural, non-static Spanish race-radio messages grounded in live LMU telemetry,
and handles multimodal Push-to-Talk audio questions in a single low-latency call.
"""
from __future__ import annotations

import logging
import re
from collections import deque
from typing import Deque, Optional

import requests

from src.config import Config
from src.models import RaceEvent, TelemetrySnapshot

logger = logging.getLogger(__name__)


STYLE_PROMPTS = {
    "wec_pro": (
        "Tu personalidad es la de un ingeniero de pista profesional del WEC / F1: "
        "sereno, técnico, directo, preciso y confiable. Hablas como por radio de boxes real "
        "(usa términos naturales del motorsport como 'box, box', 'lift and coast', 'ritmo', "
        "'gap', 'energía virtual', 'sector', 'tráfico', pero siempre en español natural)."
    ),
    "motivador": (
        "Tu personalidad es la de un ingeniero de pista cercano y motivador: "
        "das datos claros y útiles pero con energía positiva, celebras el buen ritmo y "
        "animas al piloto en los momentos tensos sin perder precisión técnica."
    ),
    "acido": (
        "Tu personalidad es la de un ingeniero de pista veterano con humor irónico y ácido: "
        "das los datos técnicos exactos pero con comentarios ingeniosos cuando el piloto "
        "calienta demasiado las gomas o deja acercarse al rival."
    ),
}


def _clean_for_speech(text: str) -> str:
    """Strip markdown, quotes, or stage directions so TTS sounds 100% like real radio."""
    text = re.sub(r"[*_`#>\[\]]+", "", text)
    text = re.sub(r"\(.*?\)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip('"').strip("'")


class AIRaceEngineer:
    """Generates dynamic radio callouts and answers Push-to-Talk voice questions."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._history: Deque[tuple[str, str]] = deque(maxlen=6)  # (role, text)
        self._gemini_client = None

        if self.config.ai_provider == "gemini" and self.config.gemini_api_key and not self.config.gemini_api_key.startswith("TU_CLAVE"):
            try:
                from google import genai
                self._gemini_client = genai.Client(api_key=self.config.gemini_api_key)
            except Exception as exc:
                logger.warning("No se pudo inicializar Gemini client: %s", exc)

    @property
    def is_ai_ready(self) -> bool:
        if self.config.ai_provider == "gemini":
            return self._gemini_client is not None
        if self.config.ai_provider == "ollama":
            return True
        return False

    def _build_system_instruction(self) -> str:
        style = STYLE_PROMPTS.get(self.config.engineer_style, STYLE_PROMPTS["wec_pro"])
        return (
            f"Eres {self.config.engineer_name}, el ingeniero de pista en tiempo real de {self.config.driver_name} "
            f"en el simulador Le Mans Ultimate (WEC).\n"
            f"{style}\n\n"
            "REGLAS ESTRICTAS DE RADIO DE CARRERA:\n"
            "1. Responde SIEMPRE en español natural hablado, SIN asteriscos, SIN listas, SIN emojis ni acotaciones.\n"
            "2. Sé MUY BREVE y directo: máximo 1 o 2 frases cortas (10 a 26 palabras), porque el piloto va a 300 km/h.\n"
            "3. Nunca repitas literalmente frases anteriores; varía tu forma de hablar como una persona real.\n"
            "4. Usa SOLO los datos de telemetría proporcionados. Si un dato no está disponible, dilo brevemente sin inventarlo.\n"
            "5. Redondea números para que suenen naturales por radio (ej. 'un segundo y medio', 'ciento ocho grados', 'dos vueltas de energía').\n"
            "6. Adapta siempre tu enfoque a la sesión actual: en Prácticas céntrate en ritmo, gomas, frenos y grip; en Clasificación céntrate en vuelta limpia, posición provisional y tiempo restante; en Carrera céntrate en estrategia, rivales, tráfico y gestión."
        )

    def _history_block(self) -> str:
        if not self._history:
            return ""
        lines = ["Últimos mensajes por radio (no te repitas):"]
        for role, msg in self._history:
            lines.append(f"- {role}: {msg}")
        return "\n".join(lines) + "\n\n"

    def generate_event_callout(self, event: RaceEvent, snapshot: TelemetrySnapshot) -> str:
        """Generate a dynamic, non-static radio message for a detected race event."""
        prompt = (
            f"{self._history_block()}"
            f"TELEMETRÍA EN VIVO:\n{snapshot.to_engineer_context()}\n\n"
            f"EVENTO DETECTADO ({event.event_type}):\n{event.summary}\n\n"
            "Genera el mensaje de radio exacto que le dirías ahora mismo al piloto:"
        )

        reply = self._call_llm_text(prompt)
        if not reply:
            reply = self._fallback_callout(event, snapshot)

        reply = _clean_for_speech(reply)
        self._history.append(("Ingeniero", reply))
        return reply

    def answer_driver_text(self, question: str, snapshot: TelemetrySnapshot) -> str:
        """Answer a text question from the driver using live telemetry."""
        self._history.append(("Piloto", question))
        prompt = (
            f"{self._history_block()}"
            f"TELEMETRÍA EN VIVO:\n{snapshot.to_engineer_context()}\n\n"
            f"PREGUNTA DEL PILOTO POR RADIO:\n\"{question}\"\n\n"
            "Responde por radio de forma clara, técnica y concisa:"
        )
        reply = self._call_llm_text(prompt)
        if not reply:
            reply = "Copiado, pero ahora mismo no tengo conexión con el muro de IA. Revisa tu clave en el archivo .env."

        reply = _clean_for_speech(reply)
        self._history.append(("Ingeniero", reply))
        return reply

    def answer_driver_audio(self, wav_bytes: bytes, snapshot: TelemetrySnapshot) -> str:
        """Send Push-to-Talk audio directly to Gemini in one multimodal call (STT + reasoning)."""
        if self.config.ai_provider == "gemini" and self._gemini_client is not None:
            try:
                from google.genai import types

                prompt = (
                    f"{self._history_block()}"
                    f"TELEMETRÍA EN VIVO:\n{snapshot.to_engineer_context()}\n\n"
                    "El piloto acaba de pulsar el botón de radio (Push-to-Talk) y te habla en el audio adjunto. "
                    "Escucha su pregunta y respóndele directamente por radio usando la telemetría en vivo. "
                    "Si el audio es ruido o no se entiende nada, pídele brevemente que repita."
                )
                response = self._gemini_client.models.generate_content(
                    model=self.config.gemini_model,
                    contents=[
                        types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        system_instruction=self._build_system_instruction(),
                        temperature=0.7,
                        max_output_tokens=110,
                    ),
                )
                text = (response.text or "").strip()
                if text:
                    cleaned = _clean_for_speech(text)
                    self._history.append(("Piloto", "[Mensaje de voz PTT]"))
                    self._history.append(("Ingeniero", cleaned))
                    return cleaned
            except Exception as exc:
                logger.error("Error en Gemini multimodal PTT: %s", exc)
                return "Perdona, se cortó la radio del muro. ¿Puedes repetir?"

        return (
            "El Push-to-Talk por voz requiere Gemini API configurada en el archivo .env. "
            "Añade tu clave gratuita de Google AI Studio y reinicia."
        )

    def _call_llm_text(self, prompt: str) -> Optional[str]:
        if self.config.ai_provider == "gemini" and self._gemini_client is not None:
            try:
                from google.genai import types

                response = self._gemini_client.models.generate_content(
                    model=self.config.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=self._build_system_instruction(),
                        temperature=0.8,
                        max_output_tokens=100,
                    ),
                )
                return (response.text or "").strip()
            except Exception as exc:
                logger.error("Error llamando a Gemini: %s", exc)
                return None

        if self.config.ai_provider == "ollama":
            try:
                resp = requests.post(
                    f"{self.config.ollama_url}/api/chat",
                    json={
                        "model": self.config.ollama_model,
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": self._build_system_instruction()},
                            {"role": "user", "content": prompt},
                        ],
                        "options": {"temperature": 0.75, "num_predict": 90},
                    },
                    timeout=12.0,
                )
                if resp.status_code == 200:
                    return resp.json().get("message", {}).get("content", "").strip()
            except Exception as exc:
                logger.error("Error llamando a Ollama: %s", exc)
                return None

        return None

    @staticmethod
    def _fallback_callout(event: RaceEvent, snap: TelemetrySnapshot) -> str:
        """Minimal backup when no API key is set yet so demo mode still speaks."""
        et = event.event_type
        if et == "session_change":
            return f"Cambiamos a sesión de {snap.session_type} en {snap.track_name}. Radio lista."
        if et == "quali_lap":
            return f"Vuelta de clasificación completada, estás provisionalmente P{snap.class_position} en clase."
        if et == "quali_2min":
            return f"Quedan dos minutos de clasificación, estás P{snap.class_position} en clase. Atento al último intento."
        if et == "formation_lap":
            return f"Vuelta de formación en marcha desde P{snap.position}. Calienta frenos y neumáticos."
        if et == "race_countdown":
            return "Atento a la salida, máxima concentración."
        if et == "race_start_green":
            return "¡Bandera verde, vamos! Ojo en la primera curva."
        if et == "full_course_yellow":
            return "¡Full Course Yellow! Baja a ochenta y pon el limitador."
        if et == "fcy_green":
            return "¡Bandera verde, quita el limitador y gas a fondo!"
        if et == "checkered_flag":
            return f"Bandera a cuadros, terminamos P{snap.position}. Buen trabajo, tráelo a boxes."
        if et == "pit_entry_no_limiter":
            return "¡Limitador de boxes, pon el limitador ya!"
        if et == "pit_entry":
            return "Dentro de pit lane, limitador correcto, atento a tu box."
        if et == "pit_exit":
            return "Saliendo de boxes, respeta la línea blanca y cuidado con las gomas frías."
        if et == "pit_limiter_on_track":
            return "¡Tienes el limitador puesto en pista, quítalo!"
        if et == "radio_check":
            return f"Radio check positivo. Vas P{snap.position} en {snap.track_name}, todo listo."
        if et == "yellow_flag":
            sec = event.details.get("sector", "")
            eta = event.details.get("eta_sec")
            if eta is not None and eta > 1.2:
                return f"Atención, bandera amarilla adelante en el sector {sec}, a unos {eta:.0f} segundos. Precaución."
            return f"Atención, bandera amarilla inmediata en el sector {sec}. Precaución."
        if et == "tire_overheat":
            w = event.details.get("wheel", "neumático")
            t = event.details.get("temp_c", 108)
            return f"Cuidado con el {w}, sube a {t:.0f} grados. Suaviza la entrada."
        if et == "virtual_energy_window":
            return f"Ventana de boxes abierta, te queda {snap.virtual_energy_pct:.0f} por ciento de energía virtual."
        if et == "virtual_energy_critical":
            return "Box, box en esta vuelta, energía virtual al límite."
        if et == "rival_closing" and snap.car_behind:
            return f"Ojo atrás, {snap.car_behind.driver_name} ya está a {snap.car_behind.gap_sec:.1f} segundos."
        if et == "fast_traffic":
            cls_name = event.details.get("car_class", "coche más rápido")
            gap = event.details.get("gap_sec", 2.0)
            return f"Ojo a los espejos, {cls_name} acercándose rápido por detrás a {gap:.1f} segundos. Mantén tu trazada."
        if et == "black_flag":
            return "¡Atención, te han sacado bandera negra! Revisa la sanción con dirección de carrera."
        if et == "yellow_clear":
            return "Bandera verde, pista despejada. Puedes volver a apretar."
        if et == "low_grip":
            return "Cuidado, está bajando el grip en pista. Suaviza las frenadas y la tracción."
        if et == "rain_onset":
            return "Empieza a caer lluvia en pista, atento al agarre en frenada."
        return event.summary
