"""Realistic Le Mans Ultimate telemetry simulator for testing without launching the game.

Simulates a Hypercar (Ferrari 499P) stint at Circuit de la Sarthe with dynamic events:
- Lap progression & sector transitions
- Tire temperature rise & overheating on front-left
- Virtual Energy & fuel burn toward pit window
- Rival closing in from behind
- Yellow flag in Sector 2 & light rain onset
"""
from __future__ import annotations

import math
import time

from src.models import CompetitorGap, TelemetrySnapshot, WheelTelemetry


class DemoTelemetrySimulator:
    """Generates a realistic accelerated Le Mans race stint so you can test the AI engineer."""

    def __init__(self) -> None:
        self._start_time = time.time()
        self._lap_duration_sec = 42.0  # Accelerated lap (~42s real time = 1 simulated Le Mans lap)

    def start(self) -> None:
        self._start_time = time.time()

    def stop(self) -> None:
        pass

    def read(self) -> TelemetrySnapshot:
        now = time.time()
        elapsed = now - self._start_time

        lap = int(elapsed // self._lap_duration_sec) + 4  # Start on Lap 4 of a stint
        lap_pct = (elapsed % self._lap_duration_sec) / self._lap_duration_sec
        sector = 1 if lap_pct < 0.33 else (2 if lap_pct < 0.66 else 3)

        # Speed profile along Circuit de la Sarthe (Mulsanne straights + chicanes)
        speed_kph = 245.0 + 75.0 * math.sin(lap_pct * 2 * math.pi * 3)
        speed_kph = max(95.0, min(338.0, speed_kph))
        gear = max(2, min(7, int(speed_kph / 48)))
        rpm = 6200.0 + (speed_kph % 48) * 45.0

        # Tire temps: front-left heats up around t=20..40s to trigger an overheating callout
        fl_heat_spike = 26.0 if 18.0 <= elapsed <= 38.0 else 0.0
        fl_temp = 86.0 + 4.0 * math.sin(elapsed * 0.25) + fl_heat_spike
        fr_temp = 84.0 + 3.0 * math.sin(elapsed * 0.22)
        rl_temp = 82.0 + 2.5 * math.cos(elapsed * 0.2)
        rr_temp = 81.0 + 2.5 * math.cos(elapsed * 0.2)

        wear_drop = min(35.0, elapsed * 0.18)

        # Brake temps spike lightly on braking zones
        braking = speed_kph < 175.0
        brake_base = 690.0 if braking else 410.0

        # Virtual Energy & fuel deplete toward pit window around t=55s
        ve_pct = max(6.0, 29.0 - elapsed * 0.34)
        fuel_l = max(8.0, 26.0 - elapsed * 0.24)

        # Rival behind closes in from 2.4s down to 0.7s
        gap_behind = max(0.65, 2.5 - elapsed * 0.045)
        gap_ahead = max(1.1, 3.2 - elapsed * 0.02)

        # Yellow flag in Sector 2 around t=44..58s with realistic approaching countdown
        yellow_sector = 2 if 44.0 <= elapsed <= 58.0 else None
        yellow_eta_sec = max(1.0, 56.0 - elapsed) if yellow_sector is not None else None
        yellow_dist_m = (yellow_eta_sec * (speed_kph / 3.6)) if yellow_eta_sec is not None else None

        # Light rain begins at t=72s
        rain = 0.0 if elapsed < 72.0 else min(0.45, (elapsed - 72.0) * 0.02)

        last_lap = 207.420 - (0.35 if lap >= 5 else 0.0)
        best_lap = min(207.420, last_lap)

        return TelemetrySnapshot(
            timestamp=now,
            connected=True,
            source="simulator",
            track_name="Circuit de la Sarthe (Le Mans)",
            session_type="Race",
            car_name="Ferrari 499P #50",
            car_class="Hypercar",
            time_remaining_sec=max(0.0, 2140.0 - elapsed),
            rain_intensity=rain,
            track_temp_c=31.0 - rain * 6.0,
            ambient_temp_c=23.0,
            position=3,
            class_position=3,
            total_cars=38,
            lap=lap,
            sector=sector,
            lap_dist_pct=lap_pct,
            current_lap_time=lap_pct * 207.0,
            last_lap_time=last_lap,
            best_lap_time=best_lap,
            speed_kph=speed_kph,
            rpm=rpm,
            max_rpm=8500.0,
            gear=gear,
            throttle=0.1 if braking else 0.95,
            brake=0.85 if braking else 0.0,
            in_pits=False,
            pit_limiter=False,
            fuel_liters=fuel_l,
            fuel_capacity=90.0,
            fuel_per_lap=4.1,
            virtual_energy_pct=ve_pct,
            virtual_energy_per_lap=7.8,
            battery_pct=58.0 + 18.0 * math.sin(elapsed * 0.3),
            fl=WheelTelemetry(temp_c=fl_temp, wear_pct=78.0 - wear_drop, brake_temp_c=brake_base + 40.0),
            fr=WheelTelemetry(temp_c=fr_temp, wear_pct=81.0 - wear_drop * 0.9, brake_temp_c=brake_base + 20.0),
            rl=WheelTelemetry(temp_c=rl_temp, wear_pct=80.0 - wear_drop * 0.95, brake_temp_c=brake_base - 30.0),
            rr=WheelTelemetry(temp_c=rr_temp, wear_pct=82.0 - wear_drop * 0.9, brake_temp_c=brake_base - 30.0),
            water_temp_c=93.0,
            oil_temp_c=104.0,
            damage_severity=0.0,
            yellow_flag_sector=yellow_sector,
            yellow_flag_dist_m=yellow_dist_m,
            yellow_flag_eta_sec=yellow_eta_sec,
            blue_flag=False,
            penalty_count=0,
            car_ahead=CompetitorGap(driver_name="K. Kobayashi", car_class="Hypercar", position=2, gap_sec=gap_ahead),
            car_behind=CompetitorGap(driver_name="L. Vanthoor", car_class="Hypercar", position=4, gap_sec=gap_behind),
        )
