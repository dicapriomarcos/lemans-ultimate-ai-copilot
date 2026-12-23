"""LMU AI Race Engineer - Main CLI & Live Pit-Wall Dashboard."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Deque

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.ai.engineer import AIRaceEngineer
from src.audio.ptt import PushToTalkListener
from src.audio.tts import RadioSpeaker
from src.config import Config
from src.events.detector import RaceEventDetector
from src.models import EventPriority, TelemetrySnapshot, _fmt_lap
from src.telemetry.provider import LMUTelemetryProvider
from src.telemetry.simulator import DemoTelemetrySimulator

console = Console()


def list_devices() -> None:
    import sounddevice as sd
    console.print("\n[bold cyan]=== Dispositivos de Audio ===[/bold cyan]")
    console.print(str(sd.query_devices()))

    console.print("\n[bold cyan]=== Volantes / Joysticks Detectados ===[/bold cyan]")
    try:
        import pygame
        pygame.init()
        pygame.joystick.init()
        count = pygame.joystick.get_count()
        if count == 0:
            console.print("[yellow]No se detectó ningún volante o joystick conectado.[/yellow]")
        else:
            for i in range(count):
                j = pygame.joystick.Joystick(i)
                j.init()
                console.print(f"  Indice [bold green]{i}[/bold green]: {j.get_name()} ({j.get_numbuttons()} botones)")
            console.print("\nTip: Pon [bold]PTT_JOYSTICK_INDEX=<indice>[/bold] y [bold]PTT_JOYSTICK_BUTTON=<boton>[/bold] en tu archivo .env")
        pygame.quit()
    except Exception as exc:
        console.print(f"[red]Error leyendo joysticks: {exc}[/red]")


def bind_wheel_button() -> None:
    """Interactive helper: press any steering wheel button and save it straight to .env."""
    import re
    from pathlib import Path
    import pygame

    pygame.init()
    pygame.joystick.init()
    count = pygame.joystick.get_count()
    if count == 0:
        console.print("[red]No se detectó ningún volante o joystick conectado.[/red]")
        pygame.quit()
        return

    joys = []
    console.print("\n[bold cyan]=== Volantes / Joysticks detectados ===[/bold cyan]")
    for i in range(count):
        j = pygame.joystick.Joystick(i)
        j.init()
        joys.append(j)
        console.print(f"  [{i}] [bold]{j.get_name()}[/bold] ({j.get_numbuttons()} botones)")

    console.print("\n[bold yellow]👉 Pulsa AHORA el botón de tu volante que quieres usar para Push-to-Talk (Ctrl+C para cancelar)...[/bold yellow]")
    # Clear initial pressed state
    pygame.event.pump()
    initial = [[bool(j.get_button(b)) for b in range(j.get_numbuttons())] for j in joys]

    chosen = None
    try:
        while chosen is None:
            pygame.event.pump()
            for idx, j in enumerate(joys):
                for b in range(j.get_numbuttons()):
                    pressed = bool(j.get_button(b))
                    if pressed and not initial[idx][b]:
                        chosen = (idx, b, j.get_name())
                        break
                    if not pressed:
                        initial[idx][b] = False
                if chosen:
                    break
            time.sleep(0.02)
    except KeyboardInterrupt:
        console.print("\n[dim]Cancelado.[/dim]")
        pygame.quit()
        return

    pygame.quit()
    idx, btn, name = chosen
    console.print(f"\n[bold green]✅ Detectado:[/bold green] [cyan]{name}[/cyan] -> Indice [bold]{idx}[/bold], Botón [bold]{btn}[/bold]")

    env_path = Path(".env")
    if env_path.exists():
        content = env_path.read_text(encoding="utf-8")
        content = re.sub(r"(?m)^PTT_JOYSTICK_INDEX=.*$", f"PTT_JOYSTICK_INDEX={idx}", content)
        content = re.sub(r"(?m)^PTT_JOYSTICK_BUTTON=.*$", f"PTT_JOYSTICK_BUTTON={btn}", content)
        env_path.write_text(content, encoding="utf-8")
        console.print("[green]Guardado automáticamente en .env. Ya puedes usar ese botón para hablar con tu ingeniero.[/green]")
    else:
        console.print(f"[yellow]No se encontró .env. Añade: PTT_JOYSTICK_INDEX={idx} y PTT_JOYSTICK_BUTTON={btn}[/yellow]")


def list_spanish_voices() -> None:
    import edge_tts

    async def _fetch():
        voices = await edge_tts.list_voices()
        return [v for v in voices if v.get("Locale", "").startswith("es-")]

    voices = asyncio.run(_fetch())
    table = Table(title="Voces gratuitas en Español (Edge TTS)")
    table.add_column("Voice ID (para TTS_VOICE en .env)", style="cyan")
    table.add_column("Género", style="magenta")
    table.add_column("Región", style="green")
    for v in voices:
        table.add_row(v["ShortName"], v["Gender"], v["Locale"])
    console.print(table)


def test_radio(config: Config) -> None:
    console.print(f"[cyan]Probando radio con voz [bold]{config.tts_voice}[/bold] (efecto radio={config.radio_effect})...[/cyan]")
    speaker = RadioSpeaker(
        voice=config.tts_voice,
        rate=config.tts_rate,
        radio_effect=config.radio_effect,
        volume=config.radio_volume,
    )
    speaker.speak_blocking(
        "Radio check, radio check. Aquí tu ingeniero de pista de Le Mans Ultimate. "
        "Telemetría lista y conexión perfecta. Cuando quieras, salimos a pista."
    )
    console.print("[green]Prueba de radio completada.[/green]")


def build_dashboard(
    snap: TelemetrySnapshot,
    config: Config,
    ai_ready: bool,
    ptt_active: bool,
    ptt_enabled: bool,
    radio_log: Deque[tuple[str, str, str]],
) -> Panel:
    # Header status
    if snap.connected:
        src_badge = f"[bold green]CONECTADO ({snap.source})[/bold green]"
    else:
        src_badge = "[bold yellow]ESPERANDO LE MANS ULTIMATE...[/bold yellow]"

    ai_badge = (
        f"[green]IA: {config.ai_provider.upper()} ({config.gemini_model if config.ai_provider == 'gemini' else config.ollama_model})[/green]"
        if ai_ready
        else "[yellow]IA: MODO RESUMEN SIN API KEY (añade GEMINI_API_KEY en .env)[/yellow]"
    )

    if not ptt_enabled:
        ptt_badge = "[dim]PTT: Desactivado[/dim]"
    elif ptt_active:
        ptt_badge = "[bold white on red] 🔴 TRANSMITIENDO RADIO... SUELTA PARA ENVIAR [/bold white on red]"
    else:
        joy_hint = f" o Botón {config.ptt_joystick_button} volante" if config.ptt_joystick_index >= 0 else ""
        ptt_badge = f"[cyan]PTT: Mantén [{config.ptt_key.upper()}]{joy_hint} para hablar[/cyan]"

    # Telemetry table
    t = Table(show_header=False, box=None, expand=True, padding=(0, 1))
    t.add_column("A", ratio=1)
    t.add_column("B", ratio=1)
    t.add_column("C", ratio=1)

    if snap.connected:
        ve_txt = (
            f"{snap.virtual_energy_pct:.1f}% (~{snap.virtual_energy_laps_remaining:.1f}v)"
            if snap.virtual_energy_pct is not None and snap.virtual_energy_laps_remaining is not None
            else (f"{snap.virtual_energy_pct:.1f}%" if snap.virtual_energy_pct is not None else "N/D")
        )
        fuel_txt = (
            f"{snap.fuel_liters:.1f}L (~{snap.fuel_laps_remaining:.1f}v)"
            if snap.fuel_laps_remaining is not None
            else f"{snap.fuel_liters:.1f}L"
        )
        ahead_txt = f"+{snap.car_ahead.gap_sec:.2f}s ({snap.car_ahead.driver_name})" if snap.car_ahead else "--"
        behind_txt = f"-{snap.car_behind.gap_sec:.2f}s ({snap.car_behind.driver_name})" if snap.car_behind else "--"

        t.add_row(
            f"[bold]Circuito:[/bold] {snap.track_name}",
            f"[bold]Coche:[/bold] {snap.car_name}",
            f"[bold]Posición:[/bold] P{snap.position}/{snap.total_cars} (Clase P{snap.class_position})",
        )
        t.add_row(
            f"[bold]Vuelta / Sector:[/bold] V{snap.lap} · S{snap.sector} ({snap.lap_dist_pct*100:.0f}%)",
            f"[bold]Velocidad:[/bold] {snap.speed_kph:.0f} km/h (M{snap.gear})",
            f"[bold]Última / Mejor:[/bold] {_fmt_lap(snap.last_lap_time)} / {_fmt_lap(snap.best_lap_time)}",
        )
        t.add_row(
            f"[bold]Energía Virtual:[/bold] {ve_txt}",
            f"[bold]Combustible:[/bold] {fuel_txt}",
            f"[bold]Lluvia / Pista:[/bold] {snap.rain_intensity*100:.0f}% / {snap.track_temp_c:.0f}°C",
        )
        if snap.yellow_flag_sector and snap.yellow_flag_eta_sec is not None:
            yf_badge = f"🟡 S{snap.yellow_flag_sector} (~{snap.yellow_flag_eta_sec:.1f}s)"
        elif snap.yellow_flag_sector:
            yf_badge = f"🟡 S{snap.yellow_flag_sector}"
        elif snap.fast_traffic_behind:
            yf_badge = f"🔵 {snap.fast_traffic_behind.car_class} ({snap.fast_traffic_behind.gap_sec:.1f}s)"
        elif snap.blue_flag:
            yf_badge = "🔵 Azul"
        else:
            yf_badge = "🟢 Verde"
        t.add_row(
            f"[bold]Delante:[/bold] {ahead_txt}",
            f"[bold]Detrás:[/bold] {behind_txt}",
            f"[bold]Banderas:[/bold] {yf_badge}",
        )
        t.add_row(
            f"[bold]Gomas Temp:[/bold] DI {snap.fl.temp_c:.0f}° | DD {snap.fr.temp_c:.0f}° | TI {snap.rl.temp_c:.0f}° | TD {snap.rr.temp_c:.0f}°",
            f"[bold]Gomas Vida:[/bold] DI {snap.fl.wear_pct:.0f}% | DD {snap.fr.wear_pct:.0f}% | TI {snap.rl.wear_pct:.0f}% | TD {snap.rr.wear_pct:.0f}%",
            f"[bold]Frenos Max:[/bold] {max(snap.fl.brake_temp_c, snap.fr.brake_temp_c, snap.rl.brake_temp_c, snap.rr.brake_temp_c):.0f}°C",
        )
    else:
        t.add_row(
            "[dim]Abre Le Mans Ultimate y sal a pista (asegúrate de tener el plugin de Shared Memory activo).[/dim]",
            "",
            "[dim]O prueba ahora con: python main.py --demo[/dim]",
        )

    # Radio transcript table
    log_lines = Text()
    if not radio_log:
        log_lines.append("Sin transmisiones todavía...\n", style="dim")
    else:
        for ts, speaker_tag, msg in radio_log:
            style = "bold green" if speaker_tag == "INGENIERO" else "bold cyan"
            log_lines.append(f"[{ts}] ", style="dim")
            log_lines.append(f"{speaker_tag}: ", style=style)
            log_lines.append(f"{msg}\n")

    body = Table.grid(expand=True)
    body.add_row(f"{src_badge}   |   {ai_badge}")
    body.add_row(ptt_badge)
    body.add_row("")
    body.add_row(Panel(t, title="Telemetría en Vivo", border_style="blue"))
    body.add_row(Panel(log_lines, title="Radio de Boxes (Historial)", border_style="green"))

    return Panel(
        body,
        title="[bold white]🏎️  LMU AI RACE ENGINEER — MURO DE BOXES[/bold white]",
        subtitle="[dim]Ctrl+C para salir[/dim]",
        border_style="bright_blue",
    )


def run_app(args: argparse.Namespace) -> None:
    config = Config.load()
    if args.voice:
        config.tts_voice = args.voice
    if args.no_radio_effect:
        config.radio_effect = False

    provider = DemoTelemetrySimulator() if args.demo else LMUTelemetryProvider(rest_url=config.lmu_rest_url)
    detector = RaceEventDetector(proactive_min_interval_sec=config.proactive_min_interval_sec)
    engineer = AIRaceEngineer(config)

    radio_log: Deque[tuple[str, str, str]] = deque(maxlen=8)
    state = {"ptt_active": False, "latest_snap": TelemetrySnapshot()}
    ai_busy_lock = threading.Lock()

    def log_radio(who: str, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        radio_log.append((ts, who, msg))
        if not args.hud:
            style = "green" if who == "INGENIERO" else "cyan"
            console.print(f"[dim][{ts}][/dim] [bold {style}]{who}:[/bold {style}] {msg}")

    speaker = RadioSpeaker(
        voice=config.tts_voice,
        rate=config.tts_rate,
        radio_effect=config.radio_effect,
        volume=config.radio_volume,
        on_speak=lambda text: log_radio("INGENIERO", text),
    )

    def handle_ptt_state(active: bool) -> None:
        state["ptt_active"] = active
        speaker.set_ptt_active(active)

    def handle_ptt_audio(wav_bytes: bytes) -> None:
        log_radio("PILOTO", "🎙️ (Mensaje de voz enviado al muro...)")
        snap = state["latest_snap"]
        reply = engineer.answer_driver_audio(wav_bytes, snap)
        speaker.speak(reply, priority=EventPriority.CRITICAL)

    ptt = None
    if not args.no_ptt:
        ptt = PushToTalkListener(
            ptt_key=config.ptt_key,
            joystick_index=config.ptt_joystick_index,
            joystick_button=config.ptt_joystick_button,
            on_state_change=handle_ptt_state,
            on_audio_ready=handle_ptt_audio,
        )

    def dispatch_event(event, snap: TelemetrySnapshot) -> None:
        if not ai_busy_lock.acquire(blocking=False):
            return
        try:
            reply = engineer.generate_event_callout(event, snap)
            speaker.speak(reply, priority=event.priority)
        finally:
            ai_busy_lock.release()

    provider.start()
    speaker.start()
    if ptt is not None:
        ptt.start()

    try:
        # Set process priority to BELOW_NORMAL on Windows so LMU always gets full CPU/input priority
        import ctypes
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass

    try:
        if args.hud:
            with Live(
                build_dashboard(state["latest_snap"], config, engineer.is_ai_ready, False, not args.no_ptt, radio_log),
                refresh_per_second=1,
                console=console,
            ) as live:
                while True:
                    snap = provider.read()
                    state["latest_snap"] = snap

                    if snap.connected and not state["ptt_active"]:
                        events = detector.update(snap)
                        for ev in events:
                            threading.Thread(
                                target=dispatch_event, args=(ev, snap), daemon=True, name="ai-callout"
                            ).start()

                    live.update(
                        build_dashboard(
                            snap,
                            config,
                            engineer.is_ai_ready,
                            state["ptt_active"],
                            not args.no_ptt,
                            radio_log,
                        )
                    )
                    time.sleep(1.0 / config.poll_hz)
        else:
            # Ultra-lightweight mode (zero continuous console redraws -> max FPS in LMU)
            console.print("[bold cyan]LMU AI Race Engineer (Modo Ultraligero)[/bold cyan]")
            if config.ptt_joystick_index >= 0:
                console.print(f"[dim]PTT: Botón {config.ptt_joystick_button} del volante | Ctrl+C para salir[/dim]")
            else:
                console.print(f"[dim]PTT: Tecla [{config.ptt_key.upper()}] | Ctrl+C para salir[/dim]")
            console.print("[yellow]Esperando conexión con Le Mans Ultimate...[/yellow]")

            was_connected = False
            while True:
                snap = provider.read()
                state["latest_snap"] = snap

                if snap.connected and not was_connected:
                    was_connected = True
                    console.print(
                        f"[bold green]Conectado ({snap.source})[/bold green] — "
                        f"{snap.track_name} | {snap.session_type} | {snap.car_name}"
                    )
                elif not snap.connected and was_connected:
                    was_connected = False
                    console.print("[yellow]Sesión desconectada. Esperando Le Mans Ultimate...[/yellow]")

                if snap.connected and not state["ptt_active"]:
                    events = detector.update(snap)
                    for ev in events:
                        threading.Thread(
                            target=dispatch_event, args=(ev, snap), daemon=True, name="ai-callout"
                        ).start()

                time.sleep(1.0 / config.poll_hz)
    except KeyboardInterrupt:
        pass
    finally:
        if ptt is not None:
            ptt.stop()
        speaker.stop()
        provider.stop()
        console.print("\n[yellow]Ingeniero de pista desconectado. ¡Buena carrera![/yellow]")


def main() -> None:
    logging.basicConfig(
        filename="lmu_engineer.log",
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(description="Copiloto / Ingeniero de Pista IA en tiempo real para Le Mans Ultimate")
    parser.add_argument("--demo", action="store_true", help="Ejecuta una carrera simulada en Le Mans para probar sin abrir el juego")
    parser.add_argument("--test-radio", action="store_true", help="Reproduce una prueba de voz y filtro de radio")
    parser.add_argument("--list-devices", action="store_true", help="Muestra dispositivos de audio y volantes/joysticks conectados")
    parser.add_argument("--bind-wheel", action="store_true", help="Asigna interactivamente un botón de tu volante para Push-to-Talk y lo guarda en .env")
    parser.add_argument("--list-voices", action="store_true", help="Lista todas las voces gratuitas en español disponibles")
    parser.add_argument("--voice", type=str, default=None, help="Sobrescribe temporalmente la voz TTS (ej. es-MX-JorgeNeural)")
    parser.add_argument("--no-radio-effect", action="store_true", help="Desactiva el filtro de radio de boxes")
    parser.add_argument("--no-ptt", action="store_true", help="Desactiva el micrófono Push-to-Talk")
    parser.add_argument("--hud", action="store_true", help="Muestra el panel visual en vivo en consola (usa algo más de CPU que el modo ultraligero)")
    args = parser.parse_args()

    if args.list_devices:
        list_devices()
        return
    if args.bind_wheel:
        bind_wheel_button()
        return
    if args.list_voices:
        list_spanish_voices()
        return
    if args.test_radio:
        test_radio(Config.load())
        return

    run_app(args)


if __name__ == "__main__":
    main()
