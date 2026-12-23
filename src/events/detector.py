"""Proactive Race Event Detector for Le Mans Ultimate.

Analyzes live TelemetrySnapshots with hysteresis, cooldowns, and priority levels
so the AI race engineer speaks at the right moments without spamming the driver.
"""
from __future__ import annotations

from typing import List, Optional

from src.models import EventPriority, RaceEvent, TelemetrySnapshot


class RaceEventDetector:
    """Detects meaningful race events from a stream of TelemetrySnapshots."""

    def __init__(self, proactive_min_interval_sec: float = 14.0) -> None:
        self.proactive_min_interval_sec = proactive_min_interval_sec
        self._last_global_callout_ts: float = -float("inf")
        self._cooldowns: dict[str, float] = {}

        # Stateful tracking
        self._greeted: bool = False
        self._prev_session_type: Optional[str] = None
        self._prev_game_phase: Optional[int] = None
        self._prev_in_pits: Optional[bool] = None
        self._prev_lap: Optional[int] = None
        self._prev_position: Optional[int] = None
        self._prev_yellow_sector: Optional[int] = None
        self._prev_blue_flag: bool = False
        self._prev_black_flag: bool = False
        self._prev_fast_traffic_eta: Optional[float] = None
        self._prev_damage: float = 0.0
        self._prev_rain: float = 0.0
        self._prev_wetness: float = 0.0
        self._prev_grip: float = 1.0
        self._prev_penalties: int = 0
        self._prev_gap_behind: Optional[float] = None
        self._prev_gap_ahead: Optional[float] = None
        self._best_lap_seen: float = 0.0
        self._ve_warned_2laps: bool = False
        self._ve_warned_1lap: bool = False
        self._fuel_warned_2laps: bool = False
        self._fuel_warned_1lap: bool = False
        self._time_warned_10m: bool = False
        self._time_warned_5m: bool = False
        self._quali_warned_2m: bool = False
        self._last_lap_warned: bool = False
        self._last_lap_summary_lap: int = -1

    def reset(self) -> None:
        self._greeted = False
        self._prev_session_type = None
        self._prev_game_phase = None
        self._prev_in_pits = None
        self._prev_lap = None
        self._prev_position = None
        self._prev_yellow_sector = None
        self._prev_blue_flag = False
        self._prev_black_flag = False
        self._prev_fast_traffic_eta = None
        self._prev_damage = 0.0
        self._prev_rain = 0.0
        self._prev_wetness = 0.0
        self._prev_grip = 1.0
        self._prev_penalties = 0
        self._prev_gap_behind = None
        self._prev_gap_ahead = None
        self._best_lap_seen = 0.0
        self._ve_warned_2laps = False
        self._ve_warned_1lap = False
        self._fuel_warned_2laps = False
        self._fuel_warned_1lap = False
        self._time_warned_10m = False
        self._time_warned_5m = False
        self._quali_warned_2m = False
        self._last_lap_warned = False
        self._last_lap_summary_lap = -1
        self._cooldowns.clear()
        self._last_global_callout_ts = -float("inf")

    def _can_fire(self, key: str, now: float, cooldown_sec: float, priority: EventPriority) -> bool:
        if now - self._cooldowns.get(key, -float("inf")) < cooldown_sec:
            return False
        if priority < EventPriority.CRITICAL:
            if now - self._last_global_callout_ts < self.proactive_min_interval_sec:
                return False
        return True

    def _record_fire(self, key: str, now: float) -> None:
        self._cooldowns[key] = now
        self._last_global_callout_ts = now

    def update(self, snap: TelemetrySnapshot) -> List[RaceEvent]:
        if not snap.connected:
            return []

        now = snap.timestamp
        is_practice = snap.session_type in ("Practice", "Test Day", "Warmup")
        is_qualify = snap.session_type == "Qualify"
        is_race = snap.session_type == "Race"
        candidates: List[tuple[str, float, RaceEvent]] = []  # (cooldown_key, cooldown_sec, event)

        # 0. Session Change Detection (Practice -> Qualify -> Race)
        if self._prev_session_type is not None and snap.session_type != self._prev_session_type:
            # Reset per-session trackers so new session starts clean
            self._best_lap_seen = 0.0
            self._prev_lap = None
            self._prev_position = None
            self._ve_warned_2laps = False
            self._ve_warned_1lap = False
            self._fuel_warned_2laps = False
            self._fuel_warned_1lap = False
            self._time_warned_10m = False
            self._time_warned_5m = False
            self._quali_warned_2m = False
            self._last_lap_warned = False
            self._last_lap_summary_lap = -1
            self._greeted = True

            if is_qualify:
                sess_summary = (
                    f"Empieza la sesión de CLASIFICACIÓN en {snap.track_name} ({snap.time_remaining_sec/60:.0f} min). "
                    "Avisa al piloto para preparar temperatura de gomas y buscar hueco limpio."
                )
            elif is_practice:
                sess_summary = (
                    f"Estamos en sesión de PRÁCTICAS en {snap.track_name}. "
                    "Confirma telemetría lista para trabajar ritmo, gomas y frenos."
                )
            elif is_race:
                sess_summary = (
                    f"Pasamos a sesión de CARRERA en {snap.track_name}. "
                    "Confirma radio lista y concentración para la salida."
                )
            else:
                sess_summary = f"Nueva sesión ({snap.session_type}) en {snap.track_name}. Radio lista."

            candidates.append((
                f"session_{snap.session_type}",
                60.0,
                RaceEvent(
                    event_type="session_change",
                    priority=EventPriority.HIGH,
                    summary=sess_summary,
                    details={"session_type": snap.session_type},
                    timestamp=now,
                ),
            ))
        self._prev_session_type = snap.session_type

        # 1. Race Start / Session Phase Transitions (Formation, Countdown, Green, FCY, Checkered)
        if self._prev_game_phase is not None and snap.game_phase != self._prev_game_phase:
            gp = snap.game_phase
            if gp == 3:
                candidates.append((
                    "formation_lap",
                    60.0,
                    RaceEvent(
                        event_type="formation_lap",
                        priority=EventPriority.CRITICAL,
                        summary=(
                            f"Comienza la vuelta de formación desde P{snap.position} (clase P{snap.class_position}). "
                            "Recuerda calentar frenos y neumáticos y mantener tu posición."
                        ),
                        timestamp=now,
                    ),
                ))
            elif gp == 4:
                candidates.append((
                    "race_countdown",
                    30.0,
                    RaceEvent(
                        event_type="race_countdown",
                        priority=EventPriority.CRITICAL,
                        summary="Cuenta atrás para la salida. Máxima concentración, atento a la señal verde.",
                        timestamp=now,
                    ),
                ))
            elif gp == 5 and self._prev_game_phase in (3, 4):
                candidates.append((
                    "race_start_green",
                    30.0,
                    RaceEvent(
                        event_type="race_start_green",
                        priority=EventPriority.CRITICAL,
                        summary="¡BANDERA VERDE, SALIDA DE CARRERA! Mensaje ultra corto y enérgico, recuerda cuidado en la curva 1.",
                        timestamp=now,
                    ),
                ))
            elif gp == 5 and self._prev_game_phase == 6:
                candidates.append((
                    "fcy_green",
                    20.0,
                    RaceEvent(
                        event_type="fcy_green",
                        priority=EventPriority.CRITICAL,
                        summary="¡Bandera verde tras Full Course Yellow! Quita el limitador y gas a fondo.",
                        timestamp=now,
                    ),
                ))
            elif gp == 6:
                candidates.append((
                    "full_course_yellow",
                    30.0,
                    RaceEvent(
                        event_type="full_course_yellow",
                        priority=EventPriority.CRITICAL,
                        summary="¡FULL COURSE YELLOW! Avisa de inmediato para bajar a 80 km/h y activar el limitador.",
                        timestamp=now,
                    ),
                ))
            elif gp == 8:
                candidates.append((
                    "checkered_flag",
                    120.0,
                    RaceEvent(
                        event_type="checkered_flag",
                        priority=EventPriority.CRITICAL,
                        summary=(
                            f"¡Bandera a cuadros, fin de la sesión! Has terminado P{snap.position} general "
                            f"(P{snap.class_position} en clase). Da un cierre profesional y lleva el coche a boxes."
                        ),
                        timestamp=now,
                    ),
                ))
        self._prev_game_phase = snap.game_phase

        # 1b. Pit Lane Entry, Pit Exit & Pit Limiter Safety Checks
        if self._prev_in_pits is not None:
            if snap.in_pits and not self._prev_in_pits:
                if not snap.pit_limiter and snap.speed_kph > 62.0:
                    candidates.append((
                        "pit_entry_no_limiter",
                        12.0,
                        RaceEvent(
                            event_type="pit_entry_no_limiter",
                            priority=EventPriority.CRITICAL,
                            summary="¡Acabas de entrar al pit lane SIN el limitador puesto y vas rápido! Avisa de inmediato para evitar sanción.",
                            timestamp=now,
                        ),
                    ))
                else:
                    candidates.append((
                        "pit_entry",
                        20.0,
                        RaceEvent(
                            event_type="pit_entry",
                            priority=EventPriority.HIGH,
                            summary="Entrando en pit lane con limitador correcto. Confirma entrada limpia hacia tu box.",
                            timestamp=now,
                        ),
                    ))
            elif not snap.in_pits and self._prev_in_pits:
                traffic_note = ""
                if snap.fast_traffic_behind and snap.fast_traffic_behind.gap_sec <= 5.0:
                    traffic_note = f" Cuidado al incorporarte, viene un {snap.fast_traffic_behind.car_class} a {snap.fast_traffic_behind.gap_sec:.1f}s."
                elif snap.car_behind and snap.car_behind.gap_sec <= 3.5:
                    traffic_note = f" Cuidado al incorporarte, tienes tráfico a {snap.car_behind.gap_sec:.1f}s."
                candidates.append((
                    "pit_exit",
                    20.0,
                    RaceEvent(
                        event_type="pit_exit",
                        priority=EventPriority.HIGH,
                        summary=f"Saliendo de boxes. Recuerda no pisar la línea blanca y ojo con gomas frías.{traffic_note}",
                        timestamp=now,
                    ),
                ))
        self._prev_in_pits = snap.in_pits

        # Left pit limiter ON while driving on track (not during FCY)
        if not snap.in_pits and snap.pit_limiter and snap.game_phase != 6 and snap.speed_kph > 45.0:
            candidates.append((
                "pit_limiter_on_track",
                12.0,
                RaceEvent(
                    event_type="pit_limiter_on_track",
                    priority=EventPriority.CRITICAL,
                    summary="¡Tienes el limitador de boxes activado en pista! Avisa inmediatamente para que lo quite.",
                    timestamp=now,
                ),
            ))

        # 1c. Initial radio check once driver is connected and rolling
        if not self._greeted and snap.speed_kph > 25.0 and snap.game_phase not in (3, 4, 8):
            self._greeted = True
            if is_qualify:
                greet_summary = (
                    f"Radio check en CLASIFICACIÓN en {snap.track_name} ({snap.time_remaining_sec/60:.0f} min restantes). "
                    "Confirma conexión, recuerda calentar bien gomas y buscar vuelta limpia."
                )
            elif is_practice:
                greet_summary = (
                    f"Radio check en PRÁCTICAS en {snap.track_name}. "
                    "Confirma conexión y que estás listo para monitorizar ritmo, gomas y grip."
                )
            else:
                greet_summary = (
                    "Radio check inicial en carrera: confirma conexión, posición actual y breve ánimo técnico."
                )
            candidates.append((
                "radio_check",
                3600.0,
                RaceEvent(
                    event_type="radio_check",
                    priority=EventPriority.NORMAL,
                    summary=greet_summary,
                    timestamp=now,
                ),
            ))

        # 2. Puncture / Detached wheel (CRITICAL)
        for label, w in (("delantero izquierdo", snap.fl), ("delantero derecho", snap.fr),
                         ("trasero izquierdo", snap.rl), ("trasero derecho", snap.rr)):
            if w.flat or w.detached:
                candidates.append((
                    f"puncture_{label}",
                    45.0,
                    RaceEvent(
                        event_type="puncture",
                        priority=EventPriority.CRITICAL,
                        summary=f"PINCHAZO o perdida de rueda en {label}. Avisa al piloto de inmediato y sugiere entrar a boxes con cuidado.",
                        details={"wheel": label},
                        timestamp=now,
                    ),
                ))

        # 3. Yellow flag in a sector with distance/seconds ahead (CRITICAL, only while driving on track)
        if not snap.in_pits and snap.yellow_flag_sector and snap.yellow_flag_sector != self._prev_yellow_sector:
            if snap.yellow_flag_eta_sec is not None:
                if snap.yellow_flag_eta_sec <= 1.2:
                    eta_desc = "justo delante en tu zona actual"
                elif snap.yellow_flag_dist_m is not None and snap.yellow_flag_dist_m <= 450.0:
                    eta_desc = (
                        f"a unos {snap.yellow_flag_eta_sec:.1f} segundos "
                        f"(aproximadamente {round(snap.yellow_flag_dist_m / 50) * 50:.0f} metros) por delante"
                    )
                else:
                    eta_desc = f"a unos {snap.yellow_flag_eta_sec:.1f} segundos por delante"
                summary = (
                    f"Bandera amarilla adelante en el Sector {snap.yellow_flag_sector}, {eta_desc}. "
                    "Avisa SIEMPRE de la distancia/tiempo que queda hasta la bandera amarilla y pide precaución."
                )
            else:
                summary = (
                    f"Bandera amarilla en el Sector {snap.yellow_flag_sector}. "
                    "Pide precaución y recordar que no se puede adelantar."
                )
            candidates.append((
                f"yellow_s{snap.yellow_flag_sector}",
                30.0,
                RaceEvent(
                    event_type="yellow_flag",
                    priority=EventPriority.CRITICAL,
                    summary=summary,
                    details={
                        "sector": snap.yellow_flag_sector,
                        "eta_sec": snap.yellow_flag_eta_sec,
                        "dist_m": snap.yellow_flag_dist_m,
                    },
                    timestamp=now,
                ),
            ))
        elif snap.yellow_flag_sector is None and self._prev_yellow_sector is not None:
            candidates.append((
                "yellow_clear",
                15.0,
                RaceEvent(
                    event_type="yellow_clear",
                    priority=EventPriority.NORMAL,
                    summary=f"Bandera verde: se ha despejado la bandera amarilla del Sector {self._prev_yellow_sector}. Ya puedes volver a empujar.",
                    timestamp=now,
                ),
            ))
        self._prev_yellow_sector = snap.yellow_flag_sector

        # 3b. Black flag (CRITICAL)
        if snap.black_flag and not self._prev_black_flag:
            candidates.append((
                "black_flag",
                30.0,
                RaceEvent(
                    event_type="black_flag",
                    priority=EventPriority.CRITICAL,
                    summary="¡Te han sacado BANDERA NEGRA! Informa de inmediato al piloto para cumplir sanción o revisar dirección de carrera.",
                    timestamp=now,
                ),
            ))
        self._prev_black_flag = snap.black_flag

        # 4. Heavy damage increase (CRITICAL, only on track)
        if not snap.in_pits and snap.damage_severity >= 0.35 and snap.damage_severity - self._prev_damage >= 0.25:
            candidates.append((
                "damage",
                40.0,
                RaceEvent(
                    event_type="damage",
                    priority=EventPriority.CRITICAL,
                    summary=f"Se detectan danos nuevos en el coche ({snap.damage_severity*100:.0f}%). Pregunta sensaciones de direccion/aerodinamica y valora parada.",
                    details={"severity": snap.damage_severity},
                    timestamp=now,
                ),
            ))
        self._prev_damage = snap.damage_severity

        # 5. Virtual Energy pit window (LMU-specific; skip pit-window nagging in Qualify unless critical)
        ve_laps = snap.virtual_energy_laps_remaining
        if ve_laps is not None and not snap.in_pits:
            if ve_laps <= 1.15 and not self._ve_warned_1lap:
                self._ve_warned_1lap = True
                candidates.append((
                    "ve_box_now",
                    90.0,
                    RaceEvent(
                        event_type="virtual_energy_critical",
                        priority=EventPriority.CRITICAL,
                        summary=f"Energia Virtual critica: {snap.virtual_energy_pct:.1f}% (~{ve_laps:.1f} vueltas). Hay que entrar a boxes en esta vuelta (Box, box).",
                        timestamp=now,
                    ),
                ))
            elif is_race and ve_laps <= 2.3 and not self._ve_warned_2laps:
                self._ve_warned_2laps = True
                candidates.append((
                    "ve_window",
                    120.0,
                    RaceEvent(
                        event_type="virtual_energy_window",
                        priority=EventPriority.HIGH,
                        summary=f"Ventana de parada por Energia Virtual: queda {snap.virtual_energy_pct:.1f}% (~{ve_laps:.1f} vueltas). Prepara estrategia de boxes.",
                        timestamp=now,
                    ),
                ))
            elif ve_laps > 4.0:
                self._ve_warned_1lap = False
                self._ve_warned_2laps = False

        # 6. Fuel pit window (skip 2-lap pit window in Qualify since cars run low fuel)
        fuel_laps = snap.fuel_laps_remaining
        if fuel_laps is not None and not snap.in_pits:
            if fuel_laps <= 1.15 and not self._fuel_warned_1lap:
                self._fuel_warned_1lap = True
                candidates.append((
                    "fuel_box_now",
                    90.0,
                    RaceEvent(
                        event_type="fuel_critical",
                        priority=EventPriority.CRITICAL,
                        summary=f"Combustible critico: {snap.fuel_liters:.1f}L (~{fuel_laps:.1f} vueltas). Box en esta vuelta.",
                        timestamp=now,
                    ),
                ))
            elif is_race and fuel_laps <= 2.3 and not self._fuel_warned_2laps:
                self._fuel_warned_2laps = True
                candidates.append((
                    "fuel_window",
                    120.0,
                    RaceEvent(
                        event_type="fuel_window",
                        priority=EventPriority.HIGH,
                        summary=f"Combustible bajo: {snap.fuel_liters:.1f}L (~{fuel_laps:.1f} vueltas). Ventana de boxes abierta.",
                        timestamp=now,
                    ),
                ))
            elif fuel_laps > 4.0:
                self._fuel_warned_1lap = False
                self._fuel_warned_2laps = False

        # 7. Fast multiclass traffic approaching behind / Blue flag (HIGH)
        ft = snap.fast_traffic_behind
        if ft is not None and not snap.in_pits and ft.gap_sec <= 4.5:
            approaching_new = self._prev_fast_traffic_eta is None or self._prev_fast_traffic_eta > 5.0
            if approaching_new or (snap.blue_flag and not self._prev_blue_flag):
                candidates.append((
                    "fast_traffic",
                    22.0,
                    RaceEvent(
                        event_type="fast_traffic",
                        priority=EventPriority.HIGH,
                        summary=(
                            f"Tráfico rápido acercándose por detrás: un {ft.car_class} ({ft.driver_name}) "
                            f"viene a {ft.gap_sec:.1f} segundos. Avisa de qué clase viene, a cuántos segundos está "
                            "y recuerda mantener una trazada predecible."
                        ),
                        details={"car_class": ft.car_class, "driver": ft.driver_name, "gap_sec": ft.gap_sec},
                        timestamp=now,
                    ),
                ))
        elif snap.blue_flag and not self._prev_blue_flag:
            candidates.append((
                "fast_traffic",
                22.0,
                RaceEvent(
                    event_type="blue_flag",
                    priority=EventPriority.HIGH,
                    summary="Bandera azul: coche más rápido acercándose por detrás (tráfico multiclase). Avisa para mantener línea predecible.",
                    timestamp=now,
                ),
            ))
        self._prev_blue_flag = snap.blue_flag
        self._prev_fast_traffic_eta = ft.gap_sec if ft is not None else None

        # 8. Rain onset & Low Grip / Slippery Track detection (HIGH)
        if snap.rain_intensity >= 0.08 and self._prev_rain < 0.08:
            candidates.append((
                "rain_onset",
                120.0,
                RaceEvent(
                    event_type="rain_onset",
                    priority=EventPriority.HIGH,
                    summary=f"Empieza a llover en pista ({snap.rain_intensity*100:.0f}%). Avisa sobre pérdida progresiva de agarre y evaluar neumáticos de lluvia.",
                    timestamp=now,
                ),
            ))
        self._prev_rain = snap.rain_intensity

        if not snap.in_pits and snap.speed_kph > 85.0:
            if snap.track_wetness >= 0.15 and self._prev_wetness < 0.15:
                candidates.append((
                    "low_grip_wet",
                    90.0,
                    RaceEvent(
                        event_type="low_grip",
                        priority=EventPriority.HIGH,
                        summary=(
                            f"El asfalto está húmedo ({snap.track_wetness*100:.0f}%) y hay menos grip en pista. "
                            "Avisa al piloto para suavizar frenadas y aceleración."
                        ),
                        timestamp=now,
                    ),
                ))
            elif snap.track_wetness >= 0.45 and self._prev_wetness < 0.45:
                candidates.append((
                    "low_grip_flooded",
                    90.0,
                    RaceEvent(
                        event_type="low_grip",
                        priority=EventPriority.HIGH,
                        summary=(
                            f"Pista muy mojada ({snap.track_wetness*100:.0f}%), grip muy bajo y riesgo de aquaplaning. "
                            "Recomienda extremar cuidado y valorar neumáticos de lluvia."
                        ),
                        timestamp=now,
                    ),
                ))
            elif snap.grip_fraction <= 0.78 and self._prev_grip > 0.80:
                candidates.append((
                    "low_grip_surface",
                    75.0,
                    RaceEvent(
                        event_type="low_grip",
                        priority=EventPriority.HIGH,
                        summary=(
                            f"Se detecta pérdida de grip en el asfalto (agarre al {snap.grip_fraction*100:.0f}%). "
                            "Avisa al piloto para tener cuidado en apoyos y tracción."
                        ),
                        timestamp=now,
                    ),
                ))
        self._prev_wetness = snap.track_wetness
        self._prev_grip = snap.grip_fraction

        # 9. New Penalty (HIGH)
        if snap.penalty_count > self._prev_penalties:
            candidates.append((
                "penalty",
                45.0,
                RaceEvent(
                    event_type="penalty",
                    priority=EventPriority.HIGH,
                    summary=f"Nueva penalizacion registrada (total pendientes: {snap.penalty_count}). Informa al piloto.",
                    timestamp=now,
                ),
            ))
        self._prev_penalties = snap.penalty_count

        # 10. Tire overheating (HIGH)
        hot_wheels = [
            (name, w.temp_c)
            for name, w in (
                ("delantero izquierdo", snap.fl),
                ("delantero derecho", snap.fr),
                ("trasero izquierdo", snap.rl),
                ("trasero derecho", snap.rr),
            )
            if w.temp_c >= 106.0
        ]
        if hot_wheels and not snap.in_pits:
            hottest_name, hottest_temp = max(hot_wheels, key=lambda x: x[1])
            candidates.append((
                f"tire_hot_{hottest_name}",
                55.0,
                RaceEvent(
                    event_type="tire_overheat",
                    priority=EventPriority.HIGH,
                    summary=f"Neumatico {hottest_name} sobrecalentado ({hottest_temp:.0f} C). Sugiere gestionar entrada en curva o reparto de frenada.",
                    details={"wheel": hottest_name, "temp_c": hottest_temp},
                    timestamp=now,
                ),
            ))

        # 11. Tire high wear (HIGH)
        worn_wheels = [
            (name, w.wear_pct)
            for name, w in (
                ("delantero izquierdo", snap.fl),
                ("delantero derecho", snap.fr),
                ("trasero izquierdo", snap.rl),
                ("trasero derecho", snap.rr),
            )
            if 0.0 < w.wear_pct <= 28.0
        ]
        if worn_wheels and not snap.in_pits:
            worst_name, worst_wear = min(worn_wheels, key=lambda x: x[1])
            candidates.append((
                f"tire_wear_{worst_name}",
                90.0,
                RaceEvent(
                    event_type="tire_wear",
                    priority=EventPriority.HIGH,
                    summary=f"Desgaste acusado en el neumatico {worst_name} (queda {worst_wear:.0f}% de vida).",
                    timestamp=now,
                ),
            ))

        # 12. Brake overheating (HIGH)
        max_brake = max(snap.fl.brake_temp_c, snap.fr.brake_temp_c, snap.rl.brake_temp_c, snap.rr.brake_temp_c)
        if max_brake >= 830.0 and not snap.in_pits:
            candidates.append((
                "brake_overheat",
                60.0,
                RaceEvent(
                    event_type="brake_overheat",
                    priority=EventPriority.HIGH,
                    summary=f"Frenos muy calientes ({max_brake:.0f} C). Avisa al piloto para evitar fading o lift-and-coast.",
                    timestamp=now,
                ),
            ))

        # 12b. Engine / Oil overheating (HIGH)
        if (snap.water_temp_c >= 112.0 or snap.oil_temp_c >= 126.0) and not snap.in_pits:
            candidates.append((
                "engine_overheat",
                75.0,
                RaceEvent(
                    event_type="engine_overheat",
                    priority=EventPriority.HIGH,
                    summary=f"Temperatura alta de motor (agua {snap.water_temp_c:.0f} C, aceite {snap.oil_temp_c:.0f} C). Sugiere salir del rebufo o hacer lift and coast.",
                    timestamp=now,
                ),
            ))

        # 12c. Race Time Remaining Milestones (10 min, 5 min, Final Lap)
        if snap.session_type == "Race" and snap.game_phase == 5 and snap.time_remaining_sec > 0:
            if 580.0 <= snap.time_remaining_sec <= 605.0 and not self._time_warned_10m:
                self._time_warned_10m = True
                candidates.append((
                    "time_10m",
                    300.0,
                    RaceEvent(
                        event_type="time_milestone",
                        priority=EventPriority.NORMAL,
                        summary="Quedan 10 minutos de carrera. Da un breve resumen de posición, gap y energía.",
                        timestamp=now,
                    ),
                ))
            elif 285.0 <= snap.time_remaining_sec <= 305.0 and not self._time_warned_5m:
                self._time_warned_5m = True
                candidates.append((
                    "time_5m",
                    300.0,
                    RaceEvent(
                        event_type="time_milestone",
                        priority=EventPriority.NORMAL,
                        summary="Quedan 5 minutos para el final de carrera. Confirma si llegamos bien de energía/combustible.",
                        timestamp=now,
                    ),
                ))
        if (
            snap.session_type == "Race"
            and snap.game_phase == 5
            and snap.time_remaining_sec <= 1.0
            and self._prev_lap is not None
            and snap.lap > self._prev_lap
            and not self._last_lap_warned
        ):
            self._last_lap_warned = True
            candidates.append((
                "final_lap",
                300.0,
                RaceEvent(
                    event_type="final_lap",
                    priority=EventPriority.HIGH,
                    summary=f"¡Última vuelta de carrera! Vas P{snap.position} (P{snap.class_position} en clase). Avisa al piloto para traer el coche a meta.",
                    timestamp=now,
                ),
            ))

        # 12d. Qualifying 2-minute warning (HIGH)
        if is_qualify and snap.game_phase == 5 and 105.0 <= snap.time_remaining_sec <= 125.0 and not self._quali_warned_2m:
            self._quali_warned_2m = True
            candidates.append((
                "quali_2m",
                300.0,
                RaceEvent(
                    event_type="quali_2min",
                    priority=EventPriority.HIGH,
                    summary=(
                        f"Quedan 2 minutos de clasificación (vas P{snap.position} general, P{snap.class_position} en clase). "
                        "Avisa al piloto para gestionar el último intento a tiempo."
                    ),
                    timestamp=now,
                ),
            ))

        # 13. Rival closing in behind (RACE ONLY)
        if is_race and snap.car_behind and not snap.in_pits:
            gb = snap.car_behind.gap_sec
            if self._prev_gap_behind is not None and self._prev_gap_behind >= 1.5 and gb < 1.15:
                candidates.append((
                    "rival_closing",
                    50.0,
                    RaceEvent(
                        event_type="rival_closing",
                        priority=EventPriority.NORMAL,
                        summary=(
                            f"El coche de detras ({snap.car_behind.driver_name}, P{snap.car_behind.position}) "
                            f"se acerca fuerte, ya esta a {gb:.2f} segundos."
                        ),
                        timestamp=now,
                    ),
                ))
            self._prev_gap_behind = gb

        # 14. Catching car ahead (RACE ONLY)
        if is_race and snap.car_ahead and not snap.in_pits:
            ga = snap.car_ahead.gap_sec
            if self._prev_gap_ahead is not None and self._prev_gap_ahead >= 1.6 and ga < 1.0:
                candidates.append((
                    "catching_ahead",
                    55.0,
                    RaceEvent(
                        event_type="catching_ahead",
                        priority=EventPriority.NORMAL,
                        summary=(
                            f"Estas pegado a {snap.car_ahead.driver_name} (P{snap.car_ahead.position}), "
                            f"a {ga:.2f}s. Buena oportunidad para preparar adelantamiento."
                        ),
                        timestamp=now,
                    ),
                ))
            self._prev_gap_ahead = ga

        # 15. Position change (RACE ONLY)
        if is_race and self._prev_position is not None and snap.position != self._prev_position and not snap.in_pits:
            gained = snap.position < self._prev_position
            action = "Has ganado posicion" if gained else "Has perdido posicion"
            candidates.append((
                "pos_change",
                25.0,
                RaceEvent(
                    event_type="position_change",
                    priority=EventPriority.NORMAL,
                    summary=f"{action}: ahora vas P{snap.position} general (P{snap.class_position} en clase).",
                    timestamp=now,
                ),
            ))
        self._prev_position = snap.position

        # 16. Lap completed / Personal Best (Session-aware: Qualify vs Practice vs Race)
        if self._prev_lap is not None and snap.lap > self._prev_lap and snap.last_lap_time > 10.0:
            is_pb = self._best_lap_seen > 0 and snap.last_lap_time < self._best_lap_seen - 0.02
            if self._best_lap_seen == 0 or snap.last_lap_time < self._best_lap_seen:
                self._best_lap_seen = snap.last_lap_time

            if is_qualify:
                pb_txt = "Mejoras tu mejor registro personal. " if is_pb else ""
                candidates.append((
                    "quali_lap",
                    20.0,
                    RaceEvent(
                        event_type="quali_lap",
                        priority=EventPriority.HIGH,
                        summary=(
                            f"Vuelta de clasificación completada. {pb_txt}"
                            f"Posición provisional P{snap.position} general (P{snap.class_position} en clase). "
                            "Indica tiempo, posición provisional y tiempo restante de clasificación."
                        ),
                        timestamp=now,
                    ),
                ))
            elif is_pb:
                candidates.append((
                    "personal_best",
                    35.0,
                    RaceEvent(
                        event_type="personal_best",
                        priority=EventPriority.NORMAL,
                        summary=f"Nueva mejor vuelta personal en {snap.session_type}. Da un breve reporte de ritmo.",
                        timestamp=now,
                    ),
                ))
            elif snap.lap - self._last_lap_summary_lap >= (3 if is_practice else 2):
                self._last_lap_summary_lap = snap.lap
                focus = "ritmo y temperatura de gomas" if is_practice else "ritmo, gap o energía"
                candidates.append((
                    "lap_summary",
                    45.0,
                    RaceEvent(
                        event_type="lap_summary",
                        priority=EventPriority.LOW,
                        summary=f"Vuelta {snap.lap - 1} completada en {snap.session_type}. Da un breve resumen de {focus} si es útil.",
                        timestamp=now,
                    ),
                ))
        self._prev_lap = snap.lap

        # Pick highest-priority eligible event (max 1 per tick so the radio stays crisp!)
        candidates.sort(key=lambda item: item[2].priority, reverse=True)
        for key, cd, event in candidates:
            if self._can_fire(key, now, cd, event.priority):
                self._record_fire(key, now)
                return [event]

        return []
