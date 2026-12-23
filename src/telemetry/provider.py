"""Unified telemetry provider combining LMU Shared Memory and REST API."""
from __future__ import annotations

import time
from typing import Optional

from src.models import TelemetrySnapshot
from src.telemetry.lmu_rest import LMURestClient
from src.telemetry.lmu_shm import LMUSharedMemoryReader


class LMUTelemetryProvider:
    """Reads native LMU_Data Shared Memory directly with ZERO HTTP/REST polling (max FPS in LMU)."""

    def __init__(self, rest_url: str = "http://localhost:6397", enable_rest: bool = False) -> None:
        self.shm = LMUSharedMemoryReader()
        self.enable_rest = enable_rest
        self.rest = LMURestClient(base_url=rest_url) if enable_rest else None

    def start(self) -> None:
        if self.rest is not None:
            self.rest.start()

    def stop(self) -> None:
        if self.rest is not None:
            self.rest.stop()
        self.shm.close()

    def read(self) -> TelemetrySnapshot:
        now = time.time()
        snap = self.shm.read(now)
        if snap is None:
            return TelemetrySnapshot(timestamp=now, connected=False, source="disconnected")

        if self.rest is not None:
            rest_data = self.rest.get_latest()
            if rest_data.available:
                snap.source = "lmu_combined"
                if snap.virtual_energy_pct is None and rest_data.virtual_energy_pct is not None:
                    snap.virtual_energy_pct = rest_data.virtual_energy_pct
                if snap.virtual_energy_per_lap is None and rest_data.virtual_energy_per_lap is not None:
                    snap.virtual_energy_per_lap = rest_data.virtual_energy_per_lap
                if rest_data.fuel_per_lap is not None and rest_data.fuel_per_lap > 0.1:
                    snap.fuel_per_lap = rest_data.fuel_per_lap

        return snap
