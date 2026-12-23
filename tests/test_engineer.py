"""Automated tests for LMU AI Race Engineer."""
from __future__ import annotations

import numpy as np

from src.ai.engineer import AIRaceEngineer, _clean_for_speech
from src.audio.tts import apply_radio_effect
from src.config import Config
from src.events.detector import RaceEventDetector
from src.models import CompetitorGap, EventPriority, TelemetrySnapshot, WheelTelemetry
from src.telemetry.simulator import DemoTelemetrySimulator


def test_telemetry_context_formatting():
    snap = TelemetrySnapshot(
        timestamp=100.0,
        connected=True,
        source="simulator",
        track_name="Circuit de la Sarthe",
        car_name="Ferrari 499P",
        car_class="Hypercar",
        position=2,
        class_position=2,
        total_cars=30,
        lap=5,
        sector=2,
        fuel_liters=20.0,
        fuel_per_lap=4.0,
        virtual_energy_pct=24.0,
        virtual_energy_per_lap=8.0,
        car_ahead=CompetitorGap("K. Kobayashi", "Hypercar", 1, 1.4),
        car_behind=CompetitorGap("L. Vanthoor", "Hypercar", 3, 0.9),
    )
    assert snap.fuel_laps_remaining == 5.0
    assert snap.virtual_energy_laps_remaining == 3.0
    ctx = snap.to_engineer_context()
    assert "Ferrari 499P" in ctx
    assert "Energia Virtual: 24.0%" in ctx
    assert "K. Kobayashi" in ctx


def test_event_detector_critical_and_cooldowns():
    det = RaceEventDetector(proactive_min_interval_sec=15.0)

    # 1. Initial radio check
    snap1 = TelemetrySnapshot(timestamp=10.0, connected=True, speed_kph=180.0, lap=1)
    evs1 = det.update(snap1)
    assert len(evs1) == 1
    assert evs1[0].event_type == "radio_check"

    # 2. Normal event inside cooldown should be suppressed
    snap2 = TelemetrySnapshot(
        timestamp=12.0,
        connected=True,
        speed_kph=200.0,
        lap=1,
        position=2,
    )
    assert det.update(snap2) == []

    # 3. CRITICAL event (yellow flag with ETA/distance) bypasses global cooldown immediately!
    snap3 = TelemetrySnapshot(
        timestamp=13.0,
        connected=True,
        speed_kph=200.0,
        lap=1,
        position=2,
        yellow_flag_sector=2,
        yellow_flag_dist_m=320.0,
        yellow_flag_eta_sec=5.8,
    )
    evs3 = det.update(snap3)
    assert len(evs3) == 1
    assert evs3[0].event_type == "yellow_flag"
    assert evs3[0].priority == EventPriority.CRITICAL
    assert evs3[0].details["eta_sec"] == 5.8
    assert "5.8 segundos" in evs3[0].summary
    assert "300 metros" in evs3[0].summary
    assert "a 5.8 segundos / 320m por delante" in snap3.to_engineer_context()


def test_event_detector_tire_overheat_and_virtual_energy():
    det = RaceEventDetector(proactive_min_interval_sec=5.0)
    # Prime greeting
    det.update(TelemetrySnapshot(timestamp=1.0, connected=True, speed_kph=150.0))

    # Overheated front-left tire after cooldown
    snap_hot = TelemetrySnapshot(
        timestamp=10.0,
        connected=True,
        speed_kph=220.0,
        fl=WheelTelemetry(temp_c=112.0, wear_pct=70.0),
    )
    evs = det.update(snap_hot)
    assert len(evs) == 1
    assert evs[0].event_type == "tire_overheat"

    # Critical Virtual Energy (1.0 lap left -> BOX NOW)
    snap_ve = TelemetrySnapshot(
        timestamp=12.0,
        connected=True,
        speed_kph=220.0,
        virtual_energy_pct=7.5,
        virtual_energy_per_lap=7.5,
    )
    evs_ve = det.update(snap_ve)
    assert len(evs_ve) == 1
    assert evs_ve[0].event_type == "virtual_energy_critical"


def test_radio_dsp_effect_produces_valid_audio():
    sr = 24000
    t = np.linspace(0, 0.5, sr // 2, dtype=np.float32)
    sine = (np.sin(2 * np.pi * 600 * t) * 0.5).astype(np.float32)
    processed = apply_radio_effect(sine, sample_rate=sr)
    assert processed.size > sine.size  # Includes open/close squelch beeps
    assert np.isfinite(processed).all()
    assert float(np.max(np.abs(processed))) <= 1.0


def test_engineer_fallback_and_cleaning():
    cfg = Config(ai_provider="gemini", gemini_api_key="")
    eng = AIRaceEngineer(cfg)
    assert not eng.is_ai_ready
    assert _clean_for_speech('"**Box, box** (urgente) ahora!"') == "Box, box ahora!"

    sim = DemoTelemetrySimulator()
    snap = sim.read()
    det = RaceEventDetector()
    evs = det.update(snap)
    assert len(evs) == 1
    reply = eng.generate_event_callout(evs[0], snap)
    assert len(reply) > 10


def test_race_start_pits_traffic_flags_and_low_grip():
    det = RaceEventDetector(proactive_min_interval_sec=5.0)

    # Formation -> Green Flag race start
    det.update(TelemetrySnapshot(timestamp=1.0, connected=True, game_phase=3, speed_kph=60.0))
    evs_green = det.update(TelemetrySnapshot(timestamp=5.0, connected=True, game_phase=5, speed_kph=120.0))
    assert evs_green and evs_green[0].event_type == "race_start_green"

    # Fast multiclass Hypercar approaching behind at 2.6s
    evs_ft = det.update(
        TelemetrySnapshot(
            timestamp=12.0,
            connected=True,
            game_phase=5,
            speed_kph=210.0,
            fast_traffic_behind=CompetitorGap("A. Pier Guidi", "Hypercar", 1, 2.6),
        )
    )
    assert evs_ft and evs_ft[0].event_type == "fast_traffic"

    # Low grip (surface grip drop)
    evs_grip = det.update(
        TelemetrySnapshot(
            timestamp=20.0,
            connected=True,
            game_phase=5,
            speed_kph=190.0,
            grip_fraction=0.72,
        )
    )
    assert evs_grip and evs_grip[0].event_type == "low_grip"

    # Pit entry WITHOUT limiter -> CRITICAL alert
    evs_pit_in = det.update(
        TelemetrySnapshot(
            timestamp=22.0,
            connected=True,
            game_phase=5,
            in_pits=True,
            pit_limiter=False,
            speed_kph=85.0,
        )
    )
    assert evs_pit_in and evs_pit_in[0].event_type == "pit_entry_no_limiter"

    # Pit exit -> pit_exit callout
    evs_pit_out = det.update(
        TelemetrySnapshot(
            timestamp=35.0,
            connected=True,
            game_phase=5,
            in_pits=False,
            pit_limiter=False,
            speed_kph=90.0,
        )
    )
    assert evs_pit_out and evs_pit_out[0].event_type == "pit_exit"

    # Black flag -> CRITICAL alert
    evs_bf = det.update(
        TelemetrySnapshot(
            timestamp=36.0,
            connected=True,
            game_phase=5,
            black_flag=True,
            speed_kph=200.0,
        )
    )
    assert evs_bf and evs_bf[0].event_type == "black_flag"


def test_practice_and_qualifying_session_awareness():
    det = RaceEventDetector(proactive_min_interval_sec=5.0)

    # Start in Practice -> radio check mentions PRÁCTICAS
    evs_p = det.update(TelemetrySnapshot(timestamp=1.0, connected=True, session_type="Practice", speed_kph=140.0, position=5))
    assert evs_p and evs_p[0].event_type == "radio_check"
    assert "PRÁCTICAS" in evs_p[0].summary

    # Position change in Practice should NOT fire race position_change callout
    evs_p2 = det.update(TelemetrySnapshot(timestamp=10.0, connected=True, session_type="Practice", speed_kph=180.0, position=3))
    assert evs_p2 == []

    # Transition Practice -> Qualify
    evs_q = det.update(
        TelemetrySnapshot(
            timestamp=20.0,
            connected=True,
            session_type="Qualify",
            time_remaining_sec=600.0,
            speed_kph=120.0,
            lap=1,
            position=8,
            class_position=4,
        )
    )
    assert evs_q and evs_q[0].event_type == "session_change"
    assert "CLASIFICACIÓN" in evs_q[0].summary

    # Timed Qualify lap completed -> quali_lap callout
    evs_qlap = det.update(
        TelemetrySnapshot(
            timestamp=30.0,
            connected=True,
            session_type="Qualify",
            time_remaining_sec=450.0,
            speed_kph=230.0,
            lap=2,
            last_lap_time=198.4,
            position=3,
            class_position=2,
        )
    )
    assert evs_qlap and evs_qlap[0].event_type == "quali_lap"

    # 2 minutes remaining in Qualify -> quali_2min callout
    evs_q2m = det.update(
        TelemetrySnapshot(
            timestamp=45.0,
            connected=True,
            session_type="Qualify",
            time_remaining_sec=118.0,
            speed_kph=210.0,
            lap=2,
            position=3,
            class_position=2,
        )
    )
    assert evs_q2m and evs_q2m[0].event_type == "quali_2min"


