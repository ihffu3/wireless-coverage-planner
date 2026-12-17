"""Frozen v1 API models and geometry validation."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictBool, StrictInt, StringConstraints, model_validator

SafeId = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
NonNegative = Annotated[FiniteFloat, Field(ge=0)]
Positive = Annotated[FiniteFloat, Field(gt=0)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Building(StrictModel):
    id: SafeId
    name: str = Field(min_length=1, max_length=120)
    x: FiniteFloat
    y: FiniteFloat
    baseZ: NonNegative
    widthM: Positive
    depthM: Positive
    heightM: Positive
    yawDeg: FiniteFloat
    obstructionLossDb: NonNegative


class Antenna(StrictModel):
    kind: Literal["omni", "sector"]
    gainDbi: FiniteFloat = Field(ge=-30, le=40)
    azimuthDeg: FiniteFloat = Field(ge=0, lt=360)
    downtiltDeg: FiniteFloat = Field(ge=0, le=90)
    hpbwHDeg: Positive
    hpbwVDeg: Positive
    maxAttenuationDb: FiniteFloat = Field(ge=0, le=100)


class Station(StrictModel):
    id: SafeId
    name: str = Field(min_length=1, max_length=120)
    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat = Field(gt=0, le=500)
    enabled: StrictBool
    txPowerDbm: FiniteFloat = Field(ge=-30, le=60)
    feederLossDb: FiniteFloat = Field(ge=0, le=100)
    antenna: Antenna


class Candidate(StrictModel):
    id: SafeId
    name: str = Field(min_length=1, max_length=120)
    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat = Field(gt=0, le=500)
    allowedPowerDbm: list[FiniteFloat] = Field(min_length=1, max_length=20)
    cost: NonNegative

    @model_validator(mode="after")
    def unique_power_levels(self):
        if len(set(self.allowedPowerDbm)) != len(self.allowedPowerDbm):
            raise ValueError("allowedPowerDbm must contain unique values")
        if any(power < -30 or power > 60 for power in self.allowedPowerDbm):
            raise ValueError("allowedPowerDbm must be within [-30, 60] dBm")
        return self


class Scene(StrictModel):
    widthM: FiniteFloat = Field(gt=0, le=5000)
    heightM: FiniteFloat = Field(gt=0, le=5000)
    buildings: list[Building] = Field(max_length=200)
    stations: list[Station] = Field(max_length=200)
    candidates: list[Candidate] = Field(max_length=100)

    @model_validator(mode="after")
    def validate_geometry_and_ids(self):
        def unique(values, label):
            ids = [item.id for item in values]
            if len(ids) != len(set(ids)):
                raise ValueError(f"duplicate {label} id")

        unique(self.buildings, "building")
        unique(self.stations, "station")
        unique(self.candidates, "candidate")
        for building in self.buildings:
            angle = math.radians(building.yawDeg)
            half_x = (abs(math.cos(angle)) * building.widthM + abs(math.sin(angle)) * building.depthM) / 2
            half_y = (abs(math.sin(angle)) * building.widthM + abs(math.cos(angle)) * building.depthM) / 2
            if building.x - half_x < 0 or building.x + half_x > self.widthM or building.y - half_y < 0 or building.y + half_y > self.heightM:
                raise ValueError(f"building {building.id} extends outside scene bounds")
        for station in self.stations:
            if not (0 <= station.x <= self.widthM and 0 <= station.y <= self.heightM):
                raise ValueError(f"station {station.id} is outside scene bounds")
            for building in self.buildings:
                dx, dy = station.x - building.x, station.y - building.y
                angle = math.radians(building.yawDeg)
                local_x = dx * math.cos(angle) + dy * math.sin(angle)
                local_y = -dx * math.sin(angle) + dy * math.cos(angle)
                inside_xy = abs(local_x) < building.widthM / 2 and abs(local_y) < building.depthM / 2
                inside_z = building.baseZ < station.z < building.baseZ + building.heightM
                if inside_xy and inside_z:
                    raise ValueError(f"station {station.id} is inside building {building.id}")
        for candidate in self.candidates:
            if not (0 <= candidate.x <= self.widthM and 0 <= candidate.y <= self.heightM):
                raise ValueError(f"candidate {candidate.id} is outside scene bounds")
            for building in self.buildings:
                dx, dy = candidate.x - building.x, candidate.y - building.y
                angle = math.radians(building.yawDeg)
                local_x = dx * math.cos(angle) + dy * math.sin(angle)
                local_y = -dx * math.sin(angle) + dy * math.cos(angle)
                inside_xy = abs(local_x) < building.widthM / 2 and abs(local_y) < building.depthM / 2
                inside_z = building.baseZ < candidate.z < building.baseZ + building.heightM
                if inside_xy and inside_z:
                    raise ValueError(f"candidate {candidate.id} is inside building {building.id}")
        return self


class RadioConfig(StrictModel):
    frequencyHz: FiniteFloat = Field(ge=1e6, le=1e11)
    bandwidthHz: FiniteFloat = Field(gt=0, le=1e9)
    noiseFigureDb: FiniteFloat = Field(ge=0, le=30)
    receiverGainDbi: FiniteFloat = Field(ge=-30, le=40)
    gridStepM: FiniteFloat = Field(ge=0.5, le=500)
    receiverHeightM: FiniteFloat = Field(ge=0, le=500)
    rxThresholdDbm: FiniteFloat = Field(ge=-200, le=100)
    sinrThresholdDb: FiniteFloat = Field(ge=-100, le=100)
    model: Literal["free-space", "log-distance"]
    pathLossExponent: FiniteFloat = Field(ge=1, le=6)
    referenceDistanceM: FiniteFloat = Field(ge=1, le=100)


class Project(StrictModel):
    id: SafeId
    name: str = Field(min_length=1, max_length=120)
    schemaVersion: Literal[1]
    revision: StrictInt = Field(ge=0)
    createdAt: str
    updatedAt: str
    scene: Scene
    radioConfig: RadioConfig

    @model_validator(mode="after")
    def validate_times_and_grid(self):
        try:
            datetime.fromisoformat(self.createdAt.replace("Z", "+00:00"))
            datetime.fromisoformat(self.updatedAt.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("createdAt and updatedAt must be ISO timestamps") from exc
        cols = math.ceil(self.scene.widthM / self.radioConfig.gridStepM)
        rows = math.ceil(self.scene.heightM / self.radioConfig.gridStepM)
        if cols * rows > 100000:
            raise ValueError("grid exceeds 100000 center points")
        return self


class ProjectCreate(StrictModel):
    id: SafeId | None = None
    name: str = Field(min_length=1, max_length=120)
    schemaVersion: Literal[1] = 1
    revision: StrictInt = 0
    createdAt: str | None = None
    updatedAt: str | None = None
    scene: Scene
    radioConfig: RadioConfig

    @model_validator(mode="after")
    def defaults_consistent(self):
        if self.revision != 0:
            raise ValueError("new projects must start at revision 0")
        return self


class SimulationRequest(StrictModel):
    project: Project
    seed: StrictInt = 0


class OptimizationRequest(StrictModel):
    baselineId: SafeId
    maxStations: StrictInt = Field(default=3, ge=0, le=100)
    maxEvaluations: StrictInt = Field(default=300, ge=1, le=100000)
    timeLimitSeconds: FiniteFloat = Field(default=60, gt=0, le=3600)
    coverageTarget: FiniteFloat = Field(default=0.95, ge=0, le=1)
    tolerance: FiniteFloat = Field(default=1e-9, ge=0, le=1)
    strategy: Literal["legacy", "multistart"] = "legacy"
    seed: StrictInt = 0
    startCount: StrictInt = Field(default=4, ge=1, le=16)


StrictFinite = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class AnalysisThresholds(StrictModel):
    coverageDifferencePp: StrictFinite = Field(default=0.5, ge=0, le=100)
    validAreaDifferenceRatio: StrictFinite = Field(default=0.005, ge=0, le=1)


class AnalysisGroupRequest(StrictModel):
    kind: Literal["convergence", "height"]
    experimentIds: list[SafeId] = Field(min_length=2, max_length=8)
    thresholds: AnalysisThresholds = Field(default_factory=AnalysisThresholds)


class Measurement(StrictModel):
    stationId: SafeId
    xM: StrictFinite = Field(ge=0)
    yM: StrictFinite = Field(ge=0)
    zM: StrictFinite = Field(ge=0, le=500)
    frequencyHz: StrictFinite = Field(ge=1e6, le=1e11)
    rxDbm: StrictFinite
    measurementKind: Literal["single-station-rx"]


class CalibrationImportRequest(StrictModel):
    project: Project
    csv: str


class CalibrationRequest(StrictModel):
    project: Project
    measurements: list[Measurement] = Field(min_length=1, max_length=10000)
    seed: StrictInt = 0
    validationFraction: StrictFinite = Field(default=0.25, gt=0, le=0.5)
    synthetic: StrictBool


class CalibrationVerifyRequest(StrictModel):
    project: Project


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
