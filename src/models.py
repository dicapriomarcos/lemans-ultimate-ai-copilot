from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Optional


class EventPriority(IntEnum):
    """Higher value = higher priority in radio queue."""
    LOW = 1       # General pace update, lap summary
    NORMAL = 2    # Gap changes, mild tire/brake trend
    HIGH = 3      # Tire overheating, fuel/virtual energy pit window, traffic/blue flag
    CRITICAL = 4  # Yellow flag ahead, heavy damage, puncture, pit limiter / imminent empty


@dataclass
class WheelTelemetry:
    temp_c: float = 80.0          # Average tire carcass/surface temp (C)
    wear_pct: float = 100.0       # Remaining tread % (100 = brand new, 0 = dead)
    brake_temp_c: float = 350.0   # Brake disc temperature (C)
    pressure_kpa: float = 175.0   # Tire pressure (kPa)
    flat: bool = False
    detached: bool = False


@dataclass
class CompetitorGap:
    driver_name: str = ""
    car_class: str = ""
    position: int = 0
    gap_sec: float = 0.0          # Positive = seconds ahead/behind


@dataclass
class TelemetrySnapshot:
    """Unified, clean telemetry snapshot from LMU (SHM + REST) or Simulator."""
    timestamp: float = 0.0
    connected: bool = False
    source: str = "disconnected"  # "lmu_shm", "lmu_rest", "lmu_combined", "simulator"

    # Session info
    track_name: str = "Unknown Track"
    session_type: str = "Race"    # Practice, Qualify, Race
    game_phase: int = 5           # rF2: 3=Formation, 4=Countdown, 5=Green, 6=FCY, 7=Stopped, 8=Over
    car_name: str = "Unknown Car"
    car_class: str = "Hypercar"
    time_remaining_sec: float = 0.0
    rain_intensity: float = 0.0   # 0.0 - 1.0
    track_wetness: float = 0.0    # 0.0 (dry) - 1.0 (flooded)
    grip_fraction: float = 1.0    # 0.0 - 1.0 (avg tire/track grip)
    track_temp_c: float = 28.0
    ambient_temp_c: float = 22.0

    # Player position & timing
    position: int = 1
    class_position: int = 1
    total_cars: int = 20
    lap: int = 1
    sector: int = 1               # 1, 2, or 3
    lap_dist_pct: float = 0.0     # 0.0 - 1.0
    current_lap_time: float = 0.0
    last_lap_time: float = 0.0
    best_lap_time: float = 0.0

    # Speed & powertrain
    speed_kph: float = 0.0
    rpm: float = 0.0
    max_rpm: float = 8500.0
    gear: int = 1
    throttle: float = 0.0         # 0.0 - 1.0
    brake: float = 0.0            # 0.0 - 1.0
    in_pits: bool = False
    pit_limiter: bool = False

    # Energy & Fuel (crucial in Le Mans Ultimate!)
    fuel_liters: float = 50.0
    fuel_capacity: float = 90.0
    fuel_per_lap: float = 3.2
    virtual_energy_pct: Optional[float] = None      # 0-100% (Hypercar / LMGT3 in LMU)
    virtual_energy_per_lap: Optional[float] = None  # % per lap
    battery_pct: Optional[float] = None             # Hybrid SOC 0-100%

    # Tires & Brakes
    fl: WheelTelemetry = field(default_factory=WheelTelemetry)
    fr: WheelTelemetry = field(default_factory=WheelTelemetry)
    rl: WheelTelemetry = field(default_factory=WheelTelemetry)
    rr: WheelTelemetry = field(default_factory=WheelTelemetry)

    # Engine & Damage
    water_temp_c: float = 90.0
    oil_temp_c: float = 100.0
    damage_severity: float = 0.0  # 0.0 (clean) - 1.0 (heavy damage)

    # Flags & Race Control
    yellow_flag_sector: Optional[int] = None   # 1, 2, 3 or None
    yellow_flag_dist_m: Optional[float] = None # Meters ahead to incident / yellow zone
    yellow_flag_eta_sec: Optional[float] = None # Estimated seconds ahead to yellow flag
    yellow_flag_car_class: Optional[str] = None # Vehicle class of nearest yellow incident ahead (Hypercar/LMP2/LMGT3/GTE)
    yellow_flag_car_pos: Optional[int] = None   # Race position (mPlace) of nearest yellow incident ahead
    blue_flag: bool = False
    black_flag: bool = False
    penalty_count: int = 0
    track_limits_warnings: int = 0

    # Gaps & Multiclass traffic
    car_ahead: Optional[CompetitorGap] = None
    car_behind: Optional[CompetitorGap] = None
    fast_traffic_behind: Optional[CompetitorGap] = None  # Faster class / lapping car approaching behind
    fast_traffic_dist_m: Optional[float] = None          # Meters behind for fast traffic / blue flag

    @property
    def fuel_laps_remaining(self) -> Optional[float]:
        if self.fuel_per_lap > 0.05:
            return self.fuel_liters / self.fuel_per_lap
        return None

    @property
    def virtual_energy_laps_remaining(self) -> Optional[float]:
        if self.virtual_energy_pct is not None and self.virtual_energy_per_lap and self.virtual_energy_per_lap > 0.1:
            return self.virtual_energy_pct / self.virtual_energy_per_lap
        return None

    def to_engineer_context(self) -> str:
        """Compact, structured telemetry summary for the LLM prompt."""
        lines = [
            f"Circuito: {self.track_name} | Sesion: {self.session_type} | Coche: {self.car_name} ({self.car_class})",
            f"Posicion: P{self.position}/{self.total_cars} (Clase P{self.class_position}) | Vuelta: {self.lap} | Sector: S{self.sector} ({self.lap_dist_pct*100:.0f}%)",
            f"Tiempo restante: {self.time_remaining_sec/60:.1f} min | Velocidad: {self.speed_kph:.0f} km/h | Marcha: {self.gear}",
        ]
        if self.last_lap_time > 0:
            lines.append(
                f"Ultima vuelta: {_fmt_lap(self.last_lap_time)} | Mejor vuelta: {_fmt_lap(self.best_lap_time)}"
            )
        if self.car_ahead:
            lines.append(
                f"Delante: P{self.car_ahead.position} {self.car_ahead.driver_name} ({self.car_ahead.car_class}) a +{self.car_ahead.gap_sec:.2f}s"
            )
        if self.car_behind:
            lines.append(
                f"Detras: P{self.car_behind.position} {self.car_behind.driver_name} ({self.car_behind.car_class}) a -{self.car_behind.gap_sec:.2f}s"
            )
        if self.fast_traffic_behind:
            lines.append(
                f"TRAFICO RAPIDO DETRAS: {self.fast_traffic_behind.car_class} "
                f"({self.fast_traffic_behind.driver_name}) acercandose a {self.fast_traffic_behind.gap_sec:.1f}s"
            )

        # Fuel & Virtual Energy
        energy_parts = [f"Combustible: {self.fuel_liters:.1f}L"]
        if self.fuel_laps_remaining is not None:
            energy_parts.append(f"(~{self.fuel_laps_remaining:.1f} vueltas)")
        if self.virtual_energy_pct is not None:
            ve_str = f"Energia Virtual: {self.virtual_energy_pct:.1f}%"
            if self.virtual_energy_laps_remaining is not None:
                ve_str += f" (~{self.virtual_energy_laps_remaining:.1f} vueltas)"
            energy_parts.append(ve_str)
        if self.battery_pct is not None:
            energy_parts.append(f"Hibrido/Bateria: {self.battery_pct:.0f}%")
        lines.append(" | ".join(energy_parts))

        # Tires & Brakes
        lines.append(
            f"Neumaticos Temp (C) / Vida (%): "
            f"DI {self.fl.temp_c:.0f}C/{self.fl.wear_pct:.0f}%, "
            f"DD {self.fr.temp_c:.0f}C/{self.fr.wear_pct:.0f}%, "
            f"TI {self.rl.temp_c:.0f}C/{self.rl.wear_pct:.0f}%, "
            f"TD {self.rr.temp_c:.0f}C/{self.rr.wear_pct:.0f}%"
        )
        lines.append(
            f"Frenos (C): DI {self.fl.brake_temp_c:.0f}, DD {self.fr.brake_temp_c:.0f}, "
            f"TI {self.rl.brake_temp_c:.0f}, TD {self.rr.brake_temp_c:.0f}"
        )

        # Environment & Status
        status_parts = [
            f"Pista: {self.track_temp_c:.0f}C",
            f"Lluvia: {self.rain_intensity*100:.0f}%",
            f"Humedad asfalto: {self.track_wetness*100:.0f}%",
            f"Grip: {self.grip_fraction*100:.0f}%",
            f"Danos: {self.damage_severity*100:.0f}%",
        ]
        if self.yellow_flag_sector:
            yf_txt = f"BANDERA AMARILLA Sector {self.yellow_flag_sector}"
            if self.yellow_flag_eta_sec is not None:
                if self.yellow_flag_eta_sec <= 1.0:
                    yf_txt += " (INMEDIATA / en tu zona actual)"
                else:
                    dist_part = f" / {self.yellow_flag_dist_m:.0f}m" if self.yellow_flag_dist_m is not None else ""
                    yf_txt += f" (a {self.yellow_flag_eta_sec:.1f} segundos{dist_part} por delante)"
            status_parts.append(yf_txt)
        if self.blue_flag:
            status_parts.append("BANDERA AZUL (trafico rapido)")
        if self.black_flag:
            status_parts.append("BANDERA NEGRA / SANCION GRAVE")
        if self.in_pits:
            pit_txt = "EN PIT LANE (limitador ON)" if self.pit_limiter else "EN PIT LANE (¡LIMITADOR OFF!)"
            status_parts.append(pit_txt)
        elif self.pit_limiter:
            status_parts.append("¡LIMITADOR DE PIT ACTIVADO EN PISTA!")
        if self.game_phase == 3:
            status_parts.append("VUELTA DE FORMACION")
        elif self.game_phase == 4:
            status_parts.append("CUENTA ATRAS / SALIDA INMINENTE")
        elif self.game_phase == 6:
            status_parts.append("FULL COURSE YELLOW (FCY - limite 80 km/h)")
        elif self.game_phase == 8:
            status_parts.append("BANDERA A CUADROS (FIN DE CARRERA)")
        if self.penalty_count > 0:
            status_parts.append(f"Penalizaciones pendientes: {self.penalty_count}")
        lines.append(" | ".join(status_parts))

        return "\n".join(lines)


@dataclass
class RaceEvent:
    """A detected race situation that should trigger an AI radio callout."""
    event_type: str
    priority: EventPriority
    summary: str
    details: dict = field(default_factory=dict)
    timestamp: float = 0.0


def _fmt_lap(seconds: float) -> str:
    if seconds <= 0:
        return "--:--.---"
    mins = int(seconds // 60)
    rem = seconds - mins * 60
    return f"{mins}:{rem:06.3f}"
