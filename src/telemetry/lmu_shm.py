"""Le Mans Ultimate / rFactor 2 Shared Memory reader.

Supports both:
1. `pyLMUSharedMemory` (if installed by the user), and
2. Built-in Windows mmap + ctypes reader for `$rFactor2SMMP_Telemetry$` and `$rFactor2SMMP_Scoring$`
   provided by the standard `rFactor2SharedMemoryMapPlugin_x64.dll` used by LMU tools (TinyPedal, SimHub, CrewChief).
"""
from __future__ import annotations

import ctypes
import math
import mmap
from typing import Optional

from src.models import CompetitorGap, TelemetrySnapshot, WheelTelemetry

# ---------------------------------------------------------------------------
# rFactor 2 / LMU Shared Memory ctypes structures (#pragma pack(push, 4))
# Reference: TheIronWolfModding/rF2SharedMemoryMapPlugin (rF2State.h)
# ---------------------------------------------------------------------------

MAX_MAPPED_VEHICLES = 128
SHM_TELEMETRY_NAME = "$rFactor2SMMP_Telemetry$"
SHM_SCORING_NAME = "$rFactor2SMMP_Scoring$"


class rF2Vec3(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("z", ctypes.c_double)]


class rF2Wheel(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mSuspensionDeflection", ctypes.c_double),
        ("mRideHeight", ctypes.c_double),
        ("mSuspForce", ctypes.c_double),
        ("mBrakeTemp", ctypes.c_double),       # Kelvin
        ("mBrakePressure", ctypes.c_double),
        ("mRotation", ctypes.c_double),
        ("mLateralPatchVel", ctypes.c_double),
        ("mLongitudinalPatchVel", ctypes.c_double),
        ("mLateralGroundVel", ctypes.c_double),
        ("mLongitudinalGroundVel", ctypes.c_double),
        ("mCamber", ctypes.c_double),
        ("mLateralForce", ctypes.c_double),
        ("mLongitudinalForce", ctypes.c_double),
        ("mTireLoad", ctypes.c_double),
        ("mGripFract", ctypes.c_double),
        ("mPressure", ctypes.c_double),        # kPa
        ("mTemperature", ctypes.c_double * 3), # Kelvin: left, center, right
        ("mWear", ctypes.c_double),            # 0.0 - 1.0 remaining
        ("mTerrainName", ctypes.c_char * 16),
        ("mSurfaceType", ctypes.c_ubyte),
        ("mFlat", ctypes.c_ubyte),
        ("mDetached", ctypes.c_ubyte),
        ("mStaticUndeflectedRadius", ctypes.c_ubyte),
        ("mVerticalTireDeflection", ctypes.c_double),
        ("mWheelYLocation", ctypes.c_double),
        ("mToe", ctypes.c_double),
        ("mTireCarcassTemperature", ctypes.c_double),
        ("mTireInnerLayerTemperature", ctypes.c_double * 3),
        ("mExpansion", ctypes.c_ubyte * 24),
    ]


class rF2VehicleTelemetry(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mID", ctypes.c_int),
        ("mDeltaTime", ctypes.c_double),
        ("mElapsedTime", ctypes.c_double),
        ("mLapNumber", ctypes.c_int),
        ("mLapStartET", ctypes.c_double),
        ("mVehicleName", ctypes.c_char * 64),
        ("mTrackName", ctypes.c_char * 64),
        ("mPos", rF2Vec3),
        ("mLocalVel", rF2Vec3),
        ("mLocalAccel", rF2Vec3),
        ("mOri", rF2Vec3 * 3),
        ("mLocalRot", rF2Vec3),
        ("mLocalRotAccel", rF2Vec3),
        ("mGear", ctypes.c_int),
        ("mEngineRPM", ctypes.c_double),
        ("mEngineWaterTemp", ctypes.c_double),
        ("mEngineOilTemp", ctypes.c_double),
        ("mClutchRPM", ctypes.c_double),
        ("mUnfilteredThrottle", ctypes.c_double),
        ("mUnfilteredBrake", ctypes.c_double),
        ("mUnfilteredSteering", ctypes.c_double),
        ("mUnfilteredClutch", ctypes.c_double),
        ("mFilteredThrottle", ctypes.c_double),
        ("mFilteredBrake", ctypes.c_double),
        ("mFilteredSteering", ctypes.c_double),
        ("mFilteredClutch", ctypes.c_double),
        ("mSteeringShaftTorque", ctypes.c_double),
        ("mFront3rdDeflection", ctypes.c_double),
        ("mRear3rdDeflection", ctypes.c_double),
        ("mFrontWingHeight", ctypes.c_double),
        ("mFrontRideHeight", ctypes.c_double),
        ("mRearRideHeight", ctypes.c_double),
        ("mDrag", ctypes.c_double),
        ("mFrontDownforce", ctypes.c_double),
        ("mRearDownforce", ctypes.c_double),
        ("mFuel", ctypes.c_double),
        ("mEngineMaxRPM", ctypes.c_double),
        ("mScheduledStops", ctypes.c_ubyte),
        ("mOverheating", ctypes.c_ubyte),
        ("mDetached", ctypes.c_ubyte),
        ("mHeadlights", ctypes.c_ubyte),
        ("mDentSeverity", ctypes.c_ubyte * 8),
        ("mLastImpactET", ctypes.c_double),
        ("mLastImpactMagnitude", ctypes.c_double),
        ("mLastImpactPos", rF2Vec3),
        ("mEngineTorque", ctypes.c_double),
        ("mCurrentSector", ctypes.c_int),
        ("mSpeedLimiter", ctypes.c_ubyte),
        ("mMaxGears", ctypes.c_ubyte),
        ("mFrontTireCompoundIndex", ctypes.c_ubyte),
        ("mRearTireCompoundIndex", ctypes.c_ubyte),
        ("mFuelCapacity", ctypes.c_double),
        ("mFrontFlapActivated", ctypes.c_ubyte),
        ("mRearFlapActivated", ctypes.c_ubyte),
        ("mRearFlapLegalStatus", ctypes.c_ubyte),
        ("mIgnitionStarter", ctypes.c_ubyte),
        ("mFrontTireCompoundName", ctypes.c_char * 18),
        ("mRearTireCompoundName", ctypes.c_char * 18),
        ("mSpeedLimiterAvailable", ctypes.c_ubyte),
        ("mAntiStallActivated", ctypes.c_ubyte),
        ("mUnused", ctypes.c_ubyte * 2),
        ("mVisualSteeringWheelRange", ctypes.c_float),
        ("mRearBrakeBias", ctypes.c_double),
        ("mTurboBoostPressure", ctypes.c_double),
        ("mPhysicsToGraphicsOffset", ctypes.c_float * 3),
        ("mPhysicalSteeringWheelRange", ctypes.c_float),
        ("mBatteryChargeFraction", ctypes.c_double),
        ("mElectricBoostMotorTorque", ctypes.c_double),
        ("mElectricBoostMotorRPM", ctypes.c_double),
        ("mElectricBoostMotorTemperature", ctypes.c_double),
        ("mElectricBoostWaterTemperature", ctypes.c_double),
        ("mElectricBoostMotorState", ctypes.c_ubyte),
        ("mExpansion", ctypes.c_ubyte * 111),
        ("mWheels", rF2Wheel * 4),  # FL, FR, RL, RR
    ]


class rF2Telemetry(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mVersionUpdateBegin", ctypes.c_uint),
        ("mVersionUpdateEnd", ctypes.c_uint),
        ("mBytesUpdatedHint", ctypes.c_int),
        ("mNumVehicles", ctypes.c_int),
        ("mVehicles", rF2VehicleTelemetry * MAX_MAPPED_VEHICLES),
    ]


class rF2ScoringInfo(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mTrackName", ctypes.c_char * 64),
        ("mSession", ctypes.c_int),
        ("mCurrentET", ctypes.c_double),
        ("mEndET", ctypes.c_double),
        ("mMaxLaps", ctypes.c_int),
        ("mLapDist", ctypes.c_double),
        ("mResultsStreamPointer", ctypes.c_ubyte * 8),
        ("mNumVehicles", ctypes.c_int),
        ("mGamePhase", ctypes.c_ubyte),
        ("mYellowFlagState", ctypes.c_byte),
        ("mSectorFlag", ctypes.c_byte * 3),
        ("mStartLight", ctypes.c_ubyte),
        ("mNumRedLights", ctypes.c_ubyte),
        ("mInRealtime", ctypes.c_ubyte),
        ("mPlayerName", ctypes.c_char * 32),
        ("mPlrFileName", ctypes.c_char * 64),
        ("mDarkCloud", ctypes.c_double),
        ("mRaining", ctypes.c_double),
        ("mAmbientTemp", ctypes.c_double),
        ("mTrackTemp", ctypes.c_double),
        ("mWind", rF2Vec3),
        ("mMinPathWetness", ctypes.c_double),
        ("mMaxPathWetness", ctypes.c_double),
        ("mPlaybackMode", ctypes.c_ubyte),
        ("mIsNet", ctypes.c_ubyte),
        ("mExpansion", ctypes.c_ubyte * 254),
    ]


class rF2VehicleScoring(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mID", ctypes.c_int),
        ("mDriverName", ctypes.c_char * 32),
        ("mVehicleName", ctypes.c_char * 64),
        ("mTotalLaps", ctypes.c_short),
        ("mSector", ctypes.c_byte),
        ("mFinishStatus", ctypes.c_byte),
        ("mLapDist", ctypes.c_double),
        ("mPathLateral", ctypes.c_double),
        ("mTrackEdge", ctypes.c_double),
        ("mBestSector1", ctypes.c_double),
        ("mBestSector2", ctypes.c_double),
        ("mBestLapTime", ctypes.c_double),
        ("mLastSector1", ctypes.c_double),
        ("mLastSector2", ctypes.c_double),
        ("mLastLapTime", ctypes.c_double),
        ("mCurSector1", ctypes.c_double),
        ("mCurSector2", ctypes.c_double),
        ("mNumPitstops", ctypes.c_short),
        ("mNumPenalties", ctypes.c_short),
        ("mIsPlayer", ctypes.c_ubyte),
        ("mControl", ctypes.c_byte),
        ("mInPits", ctypes.c_ubyte),
        ("mPlace", ctypes.c_ubyte),
        ("mVehicleClass", ctypes.c_char * 32),
        ("mTimeBehindNext", ctypes.c_double),
        ("mLapsBehindNext", ctypes.c_int),
        ("mTimeBehindLeader", ctypes.c_double),
        ("mLapsBehindLeader", ctypes.c_int),
        ("mLapStartET", ctypes.c_double),
        ("mPos", rF2Vec3),
        ("mLocalVel", rF2Vec3),
        ("mLocalAccel", rF2Vec3),
        ("mOri", rF2Vec3 * 3),
        ("mLocalRot", rF2Vec3),
        ("mLocalRotAccel", rF2Vec3),
        ("mHeadlights", ctypes.c_ubyte),
        ("mPitState", ctypes.c_ubyte),
        ("mServerScored", ctypes.c_ubyte),
        ("mIndividualPhase", ctypes.c_ubyte),
        ("mQualification", ctypes.c_int),
        ("mTimeIntoLap", ctypes.c_double),
        ("mEstimatedLapTime", ctypes.c_double),
        ("mPitGroup", ctypes.c_char * 24),
        ("mFlag", ctypes.c_ubyte),  # 0=none, 6=blue
        ("mUnderYellow", ctypes.c_ubyte),
        ("mCountLapFlag", ctypes.c_ubyte),
        ("mInGarageStall", ctypes.c_ubyte),
        ("mUpgradePack", ctypes.c_ubyte * 16),
        ("mPitLapDist", ctypes.c_float),
        ("mBestLapSector1", ctypes.c_float),
        ("mBestLapSector2", ctypes.c_float),
        ("mExpansion", ctypes.c_ubyte * 48),
    ]


class rF2Scoring(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ("mVersionUpdateBegin", ctypes.c_uint),
        ("mVersionUpdateEnd", ctypes.c_uint),
        ("mBytesUpdatedHint", ctypes.c_int),
        ("mScoringInfo", rF2ScoringInfo),
        ("mVehicles", rF2VehicleScoring * MAX_MAPPED_VEHICLES),
    ]


def _decode(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()


def _k_to_c(kelvin: float) -> float:
    return kelvin - 273.15 if kelvin > 100.0 else kelvin


def _class_speed_rank(car_class: str) -> int:
    """Lower rank = faster class in WEC / Le Mans Ultimate."""
    c = car_class.lower()
    if any(k in c for k in ("hyper", "lmh", "lmdh", "lmp1")):
        return 1
    if "lmp2" in c:
        return 2
    if "lmp3" in c:
        return 3
    if any(k in c for k in ("gt3", "lmgt3", "gte", "gt")):
        return 4
    return 5


def _session_label(session_id: int) -> str:
    if session_id == 0:
        return "Test Day"
    if 1 <= session_id <= 4:
        return "Practice"
    if 5 <= session_id <= 8:
        return "Qualify"
    if session_id == 9:
        return "Warmup"
    if 10 <= session_id <= 13:
        return "Race"
    return "Session"


def _wheel_from_rf2(w, brake_is_celsius: bool = False) -> WheelTelemetry:
    avg_temp_k = (w.mTemperature[0] + w.mTemperature[1] + w.mTemperature[2]) / 3.0
    brake_c = float(w.mBrakeTemp) if brake_is_celsius else _k_to_c(w.mBrakeTemp)
    return WheelTelemetry(
        temp_c=max(0.0, _k_to_c(avg_temp_k)),
        wear_pct=max(0.0, min(100.0, w.mWear * 100.0)),
        brake_temp_c=max(0.0, brake_c),
        pressure_kpa=max(0.0, w.mPressure),
        flat=bool(w.mFlat),
        detached=bool(w.mDetached),
    )


class LMUSharedMemoryReader:
    """Reads live telemetry & scoring from LMU native Shared Memory (`LMU_Data`) via pyLMUSharedMemory,
    with automatic fallback to legacy rFactor2 Shared Memory (`$rFactor2SMMP_*$`).
    """

    def __init__(self) -> None:
        self._lmu_mm = None
        self._tele_mm: Optional[mmap.mmap] = None
        self._scor_mm: Optional[mmap.mmap] = None
        self._last_lap_num: int = -1
        self._last_lap_fuel: Optional[float] = None
        self._estimated_fuel_per_lap: float = 0.0
        self._last_lap_ve: Optional[float] = None
        self._estimated_ve_per_lap: Optional[float] = None

    def _ensure_lmu_open(self) -> bool:
        if self._lmu_mm is not None:
            return True
        try:
            from src.telemetry.pylmu import lmu_data
            from src.telemetry.pylmu.lmu_mmap import MMapControl

            mm = MMapControl(lmu_data.LMUConstants.LMU_SHARED_MEMORY_FILE, lmu_data.LMUObjectOut)
            mm.create(access_mode=1)
            self._lmu_mm = mm
            return True
        except Exception:
            self._lmu_mm = None
            return False

    def _ensure_open(self) -> bool:
        try:
            if self._tele_mm is None:
                self._tele_mm = mmap.mmap(
                    -1, ctypes.sizeof(rF2Telemetry), tagname=SHM_TELEMETRY_NAME, access=mmap.ACCESS_READ
                )
            if self._scor_mm is None:
                self._scor_mm = mmap.mmap(
                    -1, ctypes.sizeof(rF2Scoring), tagname=SHM_SCORING_NAME, access=mmap.ACCESS_READ
                )
            return True
        except OSError:
            self._close_rf2()
            return False

    def _close_rf2(self) -> None:
        for mm in (self._tele_mm, self._scor_mm):
            if mm is not None:
                try:
                    mm.close()
                except Exception:
                    pass
        self._tele_mm = None
        self._scor_mm = None

    def close(self) -> None:
        if self._lmu_mm is not None:
            try:
                self._lmu_mm.close()
            except Exception:
                pass
            self._lmu_mm = None
        self._close_rf2()

    def read(self, now: float) -> Optional[TelemetrySnapshot]:
        # 1. Try native LMU Shared Memory (`LMU_Data`) first
        if self._ensure_lmu_open() and self._lmu_mm is not None:
            try:
                self._lmu_mm.update()
                data = self._lmu_mm.data
                info = data.scoring.scoringInfo
                tele = data.telemetry
                if info.mNumVehicles > 0:
                    count_s = min(int(info.mNumVehicles), len(data.scoring.vehScoringInfo))
                    vehicles_s = [data.scoring.vehScoringInfo[i] for i in range(count_s)]
                    player_s = next((v for v in vehicles_s if v.mIsPlayer), None)
                    player_t = None
                    if tele.playerHasVehicle and 0 <= int(tele.playerVehicleIdx) < len(tele.telemInfo):
                        player_t = tele.telemInfo[int(tele.playerVehicleIdx)]
                    elif player_s is not None:
                        count_t = min(int(tele.activeVehicles), len(tele.telemInfo))
                        player_t = next((tele.telemInfo[i] for i in range(count_t) if tele.telemInfo[i].mID == player_s.mID), None)
                    if player_s is not None and player_t is not None:
                        return self._build_snapshot(now, info, vehicles_s, player_s, player_t, source="lmu_native")
            except Exception:
                try:
                    self._lmu_mm.close()
                except Exception:
                    pass
                self._lmu_mm = None

        # 2. Fallback to legacy rFactor2 Shared Memory (`$rFactor2SMMP_*$`)
        if not self._ensure_open():
            return None

        assert self._tele_mm is not None and self._scor_mm is not None
        try:
            self._tele_mm.seek(0)
            tele = rF2Telemetry.from_buffer_copy(self._tele_mm.read(ctypes.sizeof(rF2Telemetry)))
            self._scor_mm.seek(0)
            scor = rF2Scoring.from_buffer_copy(self._scor_mm.read(ctypes.sizeof(rF2Scoring)))
        except Exception:
            self._close_rf2()
            return None

        info = scor.mScoringInfo
        if info.mNumVehicles <= 0:
            return None

        count_s = min(info.mNumVehicles, MAX_MAPPED_VEHICLES)
        vehicles_s = [scor.mVehicles[i] for i in range(count_s)]
        player_s = next((v for v in vehicles_s if v.mIsPlayer), None)
        if player_s is None:
            return None

        count_t = min(tele.mNumVehicles, MAX_MAPPED_VEHICLES)
        player_t = next((tele.mVehicles[i] for i in range(count_t) if tele.mVehicles[i].mID == player_s.mID), None)
        if player_t is None and count_t > 0:
            player_t = tele.mVehicles[0]
        if player_t is None:
            return None

        return self._build_snapshot(now, info, vehicles_s, player_s, player_t, source="lmu_shm")

    def _build_snapshot(self, now: float, info, vehicles_s: list, player_s, player_t, source: str) -> TelemetrySnapshot:
        count_s = len(vehicles_s)

        # Compute speed in km/h
        vx, vy, vz = player_t.mLocalVel.x, player_t.mLocalVel.y, player_t.mLocalVel.z
        speed_kph = math.sqrt(vx * vx + vy * vy + vz * vz) * 3.6

        # Fuel & Virtual Energy per lap tracking (100% native from LMU_Data, zero REST calls!)
        cur_lap = int(player_t.mLapNumber) + 1
        raw_ve = getattr(player_t, "mVirtualEnergy", None)
        ve_pct: Optional[float] = None
        if raw_ve is not None and 0.0 < float(raw_ve) <= 1.0:
            ve_pct = float(raw_ve) * 100.0

        if self._last_lap_num != -1 and cur_lap > self._last_lap_num:
            if self._last_lap_fuel is not None:
                burned = self._last_lap_fuel - player_t.mFuel
                if 0.2 < burned < 25.0:
                    self._estimated_fuel_per_lap = (
                        burned if self._estimated_fuel_per_lap <= 0
                        else 0.6 * self._estimated_fuel_per_lap + 0.4 * burned
                    )
            if ve_pct is not None and self._last_lap_ve is not None:
                ve_burned = self._last_lap_ve - ve_pct
                if 0.2 < ve_burned < 40.0:
                    self._estimated_ve_per_lap = (
                        ve_burned if not self._estimated_ve_per_lap
                        else 0.6 * self._estimated_ve_per_lap + 0.4 * ve_burned
                    )
            self._last_lap_fuel = player_t.mFuel
            self._last_lap_ve = ve_pct
            self._last_lap_num = cur_lap
        elif self._last_lap_num == -1:
            self._last_lap_num = cur_lap
            self._last_lap_fuel = player_t.mFuel
            self._last_lap_ve = ve_pct

        # Compute class position and gaps ahead/behind
        player_class = _decode(player_s.mVehicleClass)
        sorted_all = sorted(vehicles_s, key=lambda v: v.mPlace if v.mPlace > 0 else 999)
        class_cars = [v for v in sorted_all if _decode(v.mVehicleClass) == player_class]
        class_pos = 1
        for idx, cv in enumerate(class_cars, start=1):
            if cv.mID == player_s.mID:
                class_pos = idx
                break

        car_ahead: Optional[CompetitorGap] = None
        car_behind: Optional[CompetitorGap] = None
        for idx, v in enumerate(sorted_all):
            if v.mID == player_s.mID:
                if idx > 0:
                    prev_v = sorted_all[idx - 1]
                    car_ahead = CompetitorGap(
                        driver_name=_decode(prev_v.mDriverName),
                        car_class=_decode(prev_v.mVehicleClass),
                        position=int(prev_v.mPlace),
                        gap_sec=max(0.0, float(player_s.mTimeBehindNext)),
                    )
                if idx + 1 < len(sorted_all):
                    next_v = sorted_all[idx + 1]
                    car_behind = CompetitorGap(
                        driver_name=_decode(next_v.mDriverName),
                        car_class=_decode(next_v.mVehicleClass),
                        position=int(next_v.mPlace),
                        gap_sec=max(0.0, float(next_v.mTimeBehindNext)),
                    )
                break

        # Yellow flag sector & estimated distance/seconds ahead
        yellow_sector: Optional[int] = None
        for s_idx in range(3):
            if info.mSectorFlag[s_idx] == 1:
                yellow_sector = s_idx + 1
                break

        yellow_dist_m: Optional[float] = None
        yellow_eta_sec: Optional[float] = None
        yellow_car_class: Optional[str] = None
        yellow_car_pos: Optional[int] = None
        lap_len = float(info.mLapDist)
        if yellow_sector is not None and lap_len > 100.0:
            player_dist = float(player_s.mLapDist)
            # Method 1: Find nearest slow/stopped car on track ahead (not in pits)
            best_incident_dist: Optional[float] = None
            for v in vehicles_s:
                if v.mID == player_s.mID or v.mInPits:
                    continue
                cvx, cvy, cvz = v.mLocalVel.x, v.mLocalVel.y, v.mLocalVel.z
                car_kph = math.sqrt(cvx * cvx + cvy * cvy + cvz * cvz) * 3.6
                v_sec = 3 if int(v.mSector) == 0 else int(v.mSector)
                is_incident = (car_kph < 55.0) or (v_sec == yellow_sector and car_kph < 105.0)
                if not is_incident:
                    continue
                d_ahead = (float(v.mLapDist) - player_dist) % lap_len
                if 10.0 <= d_ahead <= min(3000.0, lap_len * 0.55):
                    if best_incident_dist is None or d_ahead < best_incident_dist:
                        best_incident_dist = d_ahead
                        yellow_car_class = _decode(v.mVehicleClass) or None
                        yellow_car_pos = int(v.mPlace) if int(v.mPlace) > 0 else None

            if best_incident_dist is not None:
                yellow_dist_m = best_incident_dist
            else:
                # Method 2: Fallback to start of the yellow-flagged sector
                raw_sec_cur = 3 if int(player_s.mSector) == 0 else int(player_s.mSector)
                if raw_sec_cur == yellow_sector:
                    yellow_dist_m = 0.0
                else:
                    sec_start_pct = {1: 0.0, 2: 1.0 / 3.0, 3: 2.0 / 3.0}[yellow_sector]
                    yellow_dist_m = ((sec_start_pct * lap_len) - player_dist) % lap_len

            if yellow_dist_m is not None:
                ref_speed_mps = max(speed_kph / 3.6, 38.0)  # Avoid division spikes in slow corners
                yellow_eta_sec = yellow_dist_m / ref_speed_mps

        # Detect faster-class / lapping traffic approaching from behind (multiclass WEC)
        fast_traffic_behind: Optional[CompetitorGap] = None
        fast_traffic_dist_m: Optional[float] = None
        if lap_len > 100.0 and not player_s.mInPits:
            player_dist = float(player_s.mLapDist)
            player_rank = _class_speed_rank(player_class)
            best_eta: Optional[float] = None
            for v in vehicles_s:
                if v.mID == player_s.mID or v.mInPits:
                    continue
                v_class = _decode(v.mVehicleClass)
                v_rank = _class_speed_rank(v_class)
                is_faster_or_lapping = (v_rank < player_rank) or (v.mTotalLaps > player_s.mTotalLaps)
                if not is_faster_or_lapping:
                    continue
                d_behind = (player_dist - float(v.mLapDist)) % lap_len
                if 8.0 <= d_behind <= 650.0:
                    cvx, cvy, cvz = v.mLocalVel.x, v.mLocalVel.y, v.mLocalVel.z
                    car_mps = max(math.sqrt(cvx * cvx + cvy * cvy + cvz * cvz), 42.0)
                    eta = d_behind / car_mps
                    if eta <= 7.5 and (best_eta is None or eta < best_eta):
                        best_eta = eta
                        fast_traffic_dist_m = d_behind
                        fast_traffic_behind = CompetitorGap(
                            driver_name=_decode(v.mDriverName),
                            car_class=v_class or "Coche rápido",
                            position=int(v.mPlace),
                            gap_sec=eta,
                        )

        # Damage severity (0.0 - 1.0)
        max_dent = max(player_t.mDentSeverity) if len(player_t.mDentSeverity) else 0
        damage_sev = min(1.0, max_dent / 2.0)
        if player_t.mDetached:
            damage_sev = 1.0

        # Sector (rF2 uses 0=S3, 1=S1, 2=S2 in mSector)
        raw_sec = int(player_s.mSector)
        sector = 3 if raw_sec == 0 else raw_sec

        lap_dist_pct = (player_s.mLapDist / info.mLapDist) if info.mLapDist > 1.0 else 0.0
        time_rem = max(0.0, info.mEndET - info.mCurrentET)

        battery_pct: Optional[float] = None
        if 0.0 <= player_t.mBatteryChargeFraction <= 1.0 and player_t.mBatteryChargeFraction > 0.0:
            battery_pct = player_t.mBatteryChargeFraction * 100.0

        # Average grip fraction across the 4 tires (rF2 mGripFract, 0..1)
        grip_vals = [float(player_t.mWheels[i].mGripFract) for i in range(4) if player_t.mWheels[i].mGripFract > 0.01]
        avg_grip = (sum(grip_vals) / len(grip_vals)) if grip_vals else 1.0

        return TelemetrySnapshot(
            timestamp=now,
            connected=True,
            source=source,
            track_name=_decode(info.mTrackName) or _decode(player_t.mTrackName),
            session_type=_session_label(info.mSession),
            game_phase=int(info.mGamePhase),
            car_name=_decode(player_t.mVehicleName),
            car_class=player_class or "Unknown",
            time_remaining_sec=time_rem,
            rain_intensity=max(0.0, min(1.0, float(info.mRaining))),
            track_wetness=max(0.0, min(1.0, float(info.mMaxPathWetness))),
            grip_fraction=max(0.0, min(1.0, avg_grip)),
            track_temp_c=float(info.mTrackTemp),
            ambient_temp_c=float(info.mAmbientTemp),
            position=int(player_s.mPlace) or 1,
            class_position=class_pos,
            total_cars=count_s,
            lap=cur_lap,
            sector=sector,
            lap_dist_pct=max(0.0, min(1.0, lap_dist_pct)),
            current_lap_time=max(0.0, float(player_s.mTimeIntoLap)),
            last_lap_time=max(0.0, float(player_s.mLastLapTime)),
            best_lap_time=max(0.0, float(player_s.mBestLapTime)),
            speed_kph=speed_kph,
            rpm=float(player_t.mEngineRPM),
            max_rpm=max(1000.0, float(player_t.mEngineMaxRPM)),
            gear=int(player_t.mGear),
            throttle=float(player_t.mUnfilteredThrottle),
            brake=float(player_t.mUnfilteredBrake),
            in_pits=bool(player_s.mInPits),
            pit_limiter=bool(player_t.mSpeedLimiter),
            fuel_liters=max(0.0, float(player_t.mFuel)),
            fuel_capacity=max(1.0, float(player_t.mFuelCapacity)),
            fuel_per_lap=self._estimated_fuel_per_lap,
            virtual_energy_pct=ve_pct,
            virtual_energy_per_lap=self._estimated_ve_per_lap,
            battery_pct=battery_pct,
            fl=_wheel_from_rf2(player_t.mWheels[0], brake_is_celsius=(source == "lmu_native")),
            fr=_wheel_from_rf2(player_t.mWheels[1], brake_is_celsius=(source == "lmu_native")),
            rl=_wheel_from_rf2(player_t.mWheels[2], brake_is_celsius=(source == "lmu_native")),
            rr=_wheel_from_rf2(player_t.mWheels[3], brake_is_celsius=(source == "lmu_native")),
            water_temp_c=float(player_t.mEngineWaterTemp),
            oil_temp_c=float(player_t.mEngineOilTemp),
            damage_severity=damage_sev,
            yellow_flag_sector=yellow_sector,
            yellow_flag_dist_m=yellow_dist_m,
            yellow_flag_eta_sec=yellow_eta_sec,
            yellow_flag_car_class=yellow_car_class,
            yellow_flag_car_pos=yellow_car_pos,
            blue_flag=(int(player_s.mFlag) == 6),
            black_flag=(int(player_s.mFlag) == 7),
            penalty_count=int(player_s.mNumPenalties),
            car_ahead=car_ahead,
            car_behind=car_behind,
            fast_traffic_behind=fast_traffic_behind,
            fast_traffic_dist_m=fast_traffic_dist_m,
        )
