"""Le Mans Ultimate local REST API reader (default http://localhost:6397).

Supplements Shared Memory with LMU-exclusive data such as Virtual Energy (%) and
strategy usage without heavy polling (throttled to ~1 Hz).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

import requests


@dataclass
class LMURestData:
    available: bool = False
    virtual_energy_pct: Optional[float] = None
    virtual_energy_per_lap: Optional[float] = None
    fuel_per_lap: Optional[float] = None
    last_updated: float = 0.0


class LMURestClient:
    """Background-throttled client for LMU's internal REST API."""

    def __init__(self, base_url: str = "http://localhost:6397", poll_interval: float = 25.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.poll_interval = poll_interval
        self._data = LMURestData()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._session = requests.Session()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="lmu-rest-poller")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def get_latest(self) -> LMURestData:
        with self._lock:
            return LMURestData(
                available=self._data.available,
                virtual_energy_pct=self._data.virtual_energy_pct,
                virtual_energy_per_lap=self._data.virtual_energy_per_lap,
                fuel_per_lap=self._data.fuel_per_lap,
                last_updated=self._data.last_updated,
            )

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._poll_once()
            self._stop_event.wait(self.poll_interval)

    def _poll_once(self) -> None:
        try:
            # LMU exposes strategy/usage and garage/PitMenu endpoints when running
            resp = self._session.get(f"{self.base_url}/rest/strategy/usage", timeout=0.6)
            if resp.status_code != 200:
                self._mark_unavailable()
                return

            payload = resp.json()
            ve_pct = self._extract_float(payload, ("currentVirtualEnergy", "virtualEnergy", "energyFraction"))
            if ve_pct is not None and 0.0 <= ve_pct <= 1.0:
                ve_pct *= 100.0

            ve_per_lap = self._extract_float(payload, ("virtualEnergyPerLap", "energyPerLap", "avgVirtualEnergy"))
            if ve_per_lap is not None and 0.0 < ve_per_lap <= 1.0:
                ve_per_lap *= 100.0

            fuel_per_lap = self._extract_float(payload, ("fuelPerLap", "avgFuelPerLap", "fuelUsage"))

            with self._lock:
                self._data = LMURestData(
                    available=True,
                    virtual_energy_pct=ve_pct,
                    virtual_energy_per_lap=ve_per_lap,
                    fuel_per_lap=fuel_per_lap,
                    last_updated=time.time(),
                )
        except Exception:
            self._mark_unavailable()

    def _mark_unavailable(self) -> None:
        with self._lock:
            self._data.available = False

    @staticmethod
    def _extract_float(obj: object, keys: tuple[str, ...]) -> Optional[float]:
        if isinstance(obj, dict):
            for k in keys:
                if k in obj and isinstance(obj[k], (int, float)):
                    return float(obj[k])
            for v in obj.values():
                found = LMURestClient._extract_float(v, keys)
                if found is not None:
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = LMURestClient._extract_float(item, keys)
                if found is not None:
                    return found
        return None
