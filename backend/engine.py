"""Deterministic, vectorized engineering-v1 radio simulation."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Callable

import numpy as np

from backend.geometry import (
    dbm_to_mw,
    free_space_path_loss_db,
    mw_to_dbm,
    point_inside_building,
    points_inside_building,
    sector_gain_dbi,
    segment_crosses_building,
    segment_crosses_building_points,
)

MODEL_VERSION = "engineering-v1"
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_CHUNK_SIZE = 512


class ComputationCancelled(Exception):
    """Raised when a caller cancels a simulation between point chunks."""


def _walk_finite(value: Any, path: str = "project", cancelled: Callable[[], bool] | None = None) -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError(f"{path} must contain only finite numbers")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if cancelled and cancelled():
                raise ComputationCancelled("simulation cancelled")
            if not isinstance(key, str):
                raise ValueError(f"{path} has a non-string key")
            _walk_finite(child, f"{path}.{key}", cancelled)
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            if cancelled and index % 128 == 0 and cancelled():
                raise ComputationCancelled("simulation cancelled")
            _walk_finite(child, f"{path}[{index}]", cancelled)
        return
    raise ValueError(f"{path} contains an unsupported value")


def _required(obj: dict, fields: tuple[str, ...], label: str) -> None:
    if not isinstance(obj, dict):
        raise ValueError(f"{label} must be an object")
    missing = [name for name in fields if name not in obj]
    if missing:
        raise ValueError(f"{label} missing required camelCase fields: {', '.join(missing)}")


def _number(value: Any, name: str, low: float | None = None, high: float | None = None,
            low_open: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be a finite number")
    result = float(value)
    if low is not None and (result <= low if low_open else result < low):
        raise ValueError(f"{name} is below its allowed range")
    if high is not None and result > high:
        raise ValueError(f"{name} is above its allowed range")
    return result


def _validate_project(project: dict[str, Any], cancelled: Callable[[], bool] | None = None) -> tuple[dict, dict, list, list, list]:
    _walk_finite(project, cancelled=cancelled)
    _required(project, ("scene", "radioConfig"), "project")
    scene, radio = project["scene"], project["radioConfig"]
    _required(scene, ("widthM", "heightM", "buildings", "stations", "candidates"), "scene")
    _required(radio, ("frequencyHz", "bandwidthHz", "noiseFigureDb", "receiverGainDbi",
                      "gridStepM", "receiverHeightM", "rxThresholdDbm", "sinrThresholdDb",
                      "model", "pathLossExponent", "referenceDistanceM"), "radioConfig")
    width = _number(scene["widthM"], "scene.widthM", 0, 5000, True)
    height = _number(scene["heightM"], "scene.heightM", 0, 5000, True)
    step = _number(radio["gridStepM"], "radioConfig.gridStepM", 0.5, 500)
    frequency = _number(radio["frequencyHz"], "radioConfig.frequencyHz", 1e6, 1e11)
    bandwidth = _number(radio["bandwidthHz"], "radioConfig.bandwidthHz", 0, 1e9, True)
    _number(radio["noiseFigureDb"], "radioConfig.noiseFigureDb", 0, 30)
    _number(radio["receiverGainDbi"], "radioConfig.receiverGainDbi", -30, 40)
    _number(radio["receiverHeightM"], "radioConfig.receiverHeightM", 0, 500)
    _number(radio["rxThresholdDbm"], "radioConfig.rxThresholdDbm", -200, 100)
    _number(radio["sinrThresholdDb"], "radioConfig.sinrThresholdDb", -100, 100)
    _number(radio["pathLossExponent"], "radioConfig.pathLossExponent", 1, 6)
    _number(radio["referenceDistanceM"], "radioConfig.referenceDistanceM", 1, 100)
    if radio["model"] not in ("free-space", "log-distance"):
        raise ValueError("radioConfig.model must be free-space or log-distance")
    buildings, stations, candidates = (scene[key] for key in ("buildings", "stations", "candidates"))
    if not all(isinstance(items, list) for items in (buildings, stations, candidates)):
        raise ValueError("buildings, stations, and candidates must be arrays")
    if max(len(buildings), len(stations), len(candidates)) > 200 or len(candidates) > 100:
        raise ValueError("scene object count exceeds the supported limit")
    cols, rows = math.ceil(width / step), math.ceil(height / step)
    if cols * rows > 100000:
        raise ValueError("grid exceeds the 100000 point limit")

    seen = set()
    for b in buildings:
        if cancelled and cancelled():
            raise ComputationCancelled("simulation cancelled")
        _required(b, ("id", "x", "y", "baseZ", "widthM", "depthM", "heightM", "yawDeg", "obstructionLossDb"), "building")
        _validate_id(b["id"], "building.id", seen)
        for key in ("x", "y", "yawDeg"):
            _number(b[key], f"building.{key}")
        _number(b["baseZ"], "building.baseZ", 0)
        for key in ("widthM", "depthM", "heightM"):
            _number(b[key], f"building.{key}", 0, low_open=True)
        _number(b["obstructionLossDb"], "building.obstructionLossDb", 0)
        yaw = math.radians(b["yawDeg"])
        ex = (abs(math.cos(yaw)) * b["widthM"] + abs(math.sin(yaw)) * b["depthM"]) / 2
        ey = (abs(math.sin(yaw)) * b["widthM"] + abs(math.cos(yaw)) * b["depthM"]) / 2
        if b["x"] - ex < -1e-9 or b["y"] - ey < -1e-9 or b["x"] + ex > width + 1e-9 or b["y"] + ey > height + 1e-9:
            raise ValueError(f"building {b['id']} must be fully inside the scene")

    station_ids = set()
    for s in stations:
        if cancelled and cancelled():
            raise ComputationCancelled("simulation cancelled")
        _required(s, ("id", "x", "y", "z", "enabled", "txPowerDbm", "feederLossDb", "antenna"), "station")
        _validate_id(s["id"], "station.id", station_ids)
        _number(s["x"], "station.x", 0, width)
        _number(s["y"], "station.y", 0, height)
        _number(s["z"], "station.z", 0, 500, True)
        if not isinstance(s["enabled"], bool):
            raise ValueError("station.enabled must be boolean")
        _number(s["txPowerDbm"], "station.txPowerDbm", -30, 60)
        _number(s["feederLossDb"], "station.feederLossDb", 0, 100)
        a = s["antenna"]
        _required(a, ("kind", "gainDbi", "azimuthDeg", "downtiltDeg", "hpbwHDeg", "hpbwVDeg", "maxAttenuationDb"), "antenna")
        if a["kind"] not in ("omni", "sector"):
            raise ValueError("antenna.kind must be omni or sector")
        _number(a["gainDbi"], "antenna.gainDbi", -30, 40)
        _number(a["azimuthDeg"], "antenna.azimuthDeg", 0, 360)
        if float(a["azimuthDeg"]) >= 360:
            raise ValueError("antenna.azimuthDeg must be less than 360")
        _number(a["downtiltDeg"], "antenna.downtiltDeg", 0, 90)
        _number(a["hpbwHDeg"], "antenna.hpbwHDeg", 0, low_open=True)
        _number(a["hpbwVDeg"], "antenna.hpbwVDeg", 0, low_open=True)
        _number(a["maxAttenuationDb"], "antenna.maxAttenuationDb", 0, 100)
        if any(point_inside_building(s["x"], s["y"], s["z"], b) for b in buildings):
            raise ValueError(f"station {s['id']} is inside a building")

    candidate_ids = set()
    for c in candidates:
        if cancelled and cancelled():
            raise ComputationCancelled("simulation cancelled")
        _required(c, ("id", "x", "y", "z", "allowedPowerDbm", "cost"), "candidate")
        _validate_id(c["id"], "candidate.id", candidate_ids)
        _number(c["x"], "candidate.x", 0, width)
        _number(c["y"], "candidate.y", 0, height)
        _number(c["z"], "candidate.z", 0, 500, True)
        _number(c["cost"], "candidate.cost", 0)
        if not isinstance(c["allowedPowerDbm"], list) or not c["allowedPowerDbm"] or len(c["allowedPowerDbm"]) > 20:
            raise ValueError("candidate.allowedPowerDbm must be an array with 1 to 20 values")
        for power in c["allowedPowerDbm"]:
            _number(power, "candidate.allowedPowerDbm[]", -30, 60)
        if len(set(c["allowedPowerDbm"])) != len(c["allowedPowerDbm"]):
            raise ValueError("candidate.allowedPowerDbm must contain unique values")
        if any(point_inside_building(c["x"], c["y"], c["z"], b) for b in buildings):
            raise ValueError(f"candidate {c['id']} is inside a building")
    return scene, radio, buildings, stations, candidates


def _validate_id(value: Any, label: str, seen: set[str]) -> None:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} must be a safe identifier")
    if value in seen:
        raise ValueError(f"duplicate ID: {value}")
    seen.add(value)


def _canonical_object(value: Any, drop_stations: bool = False) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, child in sorted(value.items()):
            if key == "name" or (drop_stations and key in ("stations", "candidates")):
                continue
            if key == "allowedPowerDbm" and isinstance(child, list):
                result[key] = sorted(child)
            else:
                result[key] = _canonical_object(child, drop_stations)
        return result
    if isinstance(value, list):
        result = [_canonical_object(child, drop_stations) for child in value]
        if result and all(isinstance(item, dict) and "id" in item for item in result):
            result.sort(key=lambda item: item["id"])
        return result
    return value


def _hash(project: dict, common: bool) -> str:
    scene = project["scene"]
    payload = {
        "modelVersion": MODEL_VERSION,
        "scene": {key: scene[key] for key in ("widthM", "heightM", "buildings", "stations", "candidates")},
        "radioConfig": project["radioConfig"],
    }
    normalized = _canonical_object(payload, drop_stations=common)
    encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def input_hash(project: dict) -> str:
    """SHA-256 over normalized calculation inputs and the engine model version."""
    _validate_project(project)
    return _hash(project, common=False)


def common_hash(project: dict) -> str:
    """SHA-256 over shared scene/radio inputs, excluding stations and candidates."""
    _validate_project(project)
    return _hash(project, common=True)


def _json_number(value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ArithmeticError("simulation generated a non-finite result")
    return value


def simulate(project: dict, progress: Callable[[float, str], None] | None = None,
             cancelled: Callable[[], bool] | None = None, *, context=None) -> dict[str, Any]:
    """Evaluate the receiver grid and materialize the legacy response shape."""
    from backend.evaluation import EvaluationContext

    evaluation_context = context if context is not None else EvaluationContext()
    return evaluation_context.materialize(project, cancelled=cancelled, progress=progress)
