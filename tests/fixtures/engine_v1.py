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


def _walk_finite(value: Any, path: str = "project") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError(f"{path} must contain only finite numbers")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path} has a non-string key")
            _walk_finite(child, f"{path}.{key}")
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            _walk_finite(child, f"{path}[{index}]")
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


def _validate_project(project: dict[str, Any]) -> tuple[dict, dict, list, list, list]:
    _walk_finite(project)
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
             cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """Evaluate the full receiver grid using bounded NumPy chunks."""
    scene, radio, buildings, all_stations, _ = _validate_project(project)
    width, height = float(scene["widthM"]), float(scene["heightM"])
    step, rx_height = float(radio["gridStepM"]), float(radio["receiverHeightM"])
    columns, rows = math.ceil(width / step), math.ceil(height / step)
    count = columns * rows
    if count > 100000:
        raise ValueError("grid exceeds the 100000 point limit")
    if progress:
        progress(0.0, "grid")
    enabled = sorted((s for s in all_stations if s["enabled"]), key=lambda s: s["id"])
    # Center every partial edge cell within its actual clipped extent.
    x_edges = np.minimum(np.arange(columns + 1, dtype=float) * step, width)
    y_edges = np.minimum(np.arange(rows + 1, dtype=float) * step, height)
    xs_1d = (x_edges[:-1] + x_edges[1:]) / 2.0
    ys_1d = (y_edges[:-1] + y_edges[1:]) / 2.0
    areas_1d = np.diff(x_edges)
    area_row = np.diff(y_edges)
    xs = np.tile(xs_1d, rows)
    ys = np.repeat(ys_1d, columns)
    areas = np.tile(areas_1d, rows) * np.repeat(area_row, columns)
    valid = np.ones(count, dtype=bool)
    for b in buildings:
        valid &= ~points_inside_building(xs, ys, rx_height, b)
    n_dbm = -174.0 + 10.0 * math.log10(float(radio["bandwidthHz"])) + float(radio["noiseFigureDb"])
    noise_mw = dbm_to_mw(n_dbm)
    rx_out = np.full(count, np.nan, dtype=float)
    sinr_out = np.full(count, np.nan, dtype=float)
    rate_out = np.full(count, np.nan, dtype=float)
    serve_out = np.full(count, None, dtype=object)
    processed = 0

    for begin in range(0, count, _CHUNK_SIZE):
        if cancelled and cancelled():
            raise ComputationCancelled("simulation cancelled")
        end = min(begin + _CHUNK_SIZE, count)
        sl = slice(begin, end)
        local_valid = valid[sl]
        n = end - begin
        if enabled:
            received_dbm = np.empty((len(enabled), n), dtype=float)
            local_x, local_y = xs[sl], ys[sl]
            local_z = np.full(n, rx_height, dtype=float)
            for index, s in enumerate(enabled):
                dx, dy, dz = local_x - s["x"], local_y - s["y"], rx_height - s["z"]
                horizontal = np.hypot(dx, dy)
                distance = np.maximum(1.0, np.sqrt(horizontal * horizontal + dz * dz))
                if radio["model"] == "free-space":
                    path_loss = 32.44 + 20.0 * math.log10(float(radio["frequencyHz"]) / 1e6) + 20.0 * np.log10(distance / 1000.0)
                else:
                    d0 = float(radio["referenceDistanceM"])
                    pl0 = free_space_path_loss_db(float(radio["frequencyHz"]), d0)
                    path_loss = pl0 + 10.0 * float(radio["pathLossExponent"]) * np.log10(np.maximum(distance, d0) / d0)
                    for b in buildings:
                        crosses = segment_crosses_building_points((float(s["x"]), float(s["y"]), float(s["z"])),
                                                                  local_x, local_y, local_z, b)
                        path_loss = path_loss + crosses * float(b["obstructionLossDb"])
                azimuth = np.degrees(np.arctan2(dx, dy)) % 360.0
                elevation = np.degrees(np.arctan2(dz, horizontal))
                if s["antenna"]["kind"] == "omni":
                    gain = np.full(n, float(s["antenna"]["gainDbi"]))
                else:
                    ant = s["antenna"]
                    az_diff = (azimuth - float(ant["azimuthDeg"]) + 180.0) % 360.0 - 180.0
                    el_diff = elevation + float(ant["downtiltDeg"])
                    cap = float(ant["maxAttenuationDb"])
                    ah = np.minimum(12.0 * (az_diff / float(ant["hpbwHDeg"])) ** 2, cap)
                    av = np.minimum(12.0 * (el_diff / float(ant["hpbwVDeg"])) ** 2, cap)
                    gain = float(ant["gainDbi"]) - np.minimum(ah + av, cap)
                received_dbm[index] = (float(s["txPowerDbm"]) + gain + float(radio["receiverGainDbi"])
                                       - float(s["feederLossDb"]) - path_loss)
            # Stations are in ID order, so first argmax makes equal-power service deterministic.
            serving_index = np.argmax(received_dbm, axis=0)
            serving_dbm = received_dbm[serving_index, np.arange(n)]
            serving_mw = np.power(10.0, serving_dbm / 10.0)
            # Sum non-serving stations directly. Subtracting the serving signal
            # from a total loses weak but meaningful interferers to cancellation.
            interference_mw = np.power(10.0, received_dbm / 10.0)
            interference_mw[serving_index, np.arange(n)] = 0.0
            interference_plus_noise = np.sum(interference_mw, axis=0) + noise_mw
            sinr = serving_mw / interference_plus_noise
            sinr_db = 10.0 * np.log10(sinr)
            rate = float(radio["bandwidthHz"]) * np.log2(1.0 + sinr)
            rx_out[sl] = serving_dbm
            sinr_out[sl] = sinr_db
            rate_out[sl] = rate
            serving_ids = np.asarray([s["id"] for s in enabled], dtype=object)
            serve_out[sl] = serving_ids[serving_index]
        else:
            rate_out[sl] = 0.0
        # Invalid points are masked at serialization as null.
        processed = end
        if progress:
            progress(processed / count if count else 1.0, "simulate")
    if cancelled and cancelled():
        raise ComputationCancelled("simulation cancelled")

    covered = valid.copy()
    if enabled:
        covered &= (rx_out >= float(radio["rxThresholdDbm"])) & (sinr_out >= float(radio["sinrThresholdDb"]))
    else:
        covered[:] = False
    valid_area = float(np.sum(areas[valid]))
    covered_area = float(np.sum(areas[covered]))
    valid_count = int(np.count_nonzero(valid))
    if valid_count == 0:
        status, coverage = "no-valid-points", None
    elif not enabled:
        status, coverage = "no-stations", 0.0
    else:
        status, coverage = "ok", covered_area / valid_area
    rx_values = rx_out[valid] if enabled else np.array([], dtype=float)
    sinr_values = sinr_out[valid] if enabled else np.array([], dtype=float)
    rate_values = rate_out[valid]
    stats = {
        "status": status,
        "coverageRatio": _json_number(coverage) if coverage is not None else None,
        "validAreaM2": _json_number(valid_area),
        "coveredAreaM2": _json_number(covered_area),
        "validPointCount": valid_count,
        "rxP10Dbm": _json_number(float(np.percentile(rx_values, 10, method="linear"))) if rx_values.size else None,
        "sinrP10Db": _json_number(float(np.percentile(sinr_values, 10, method="linear"))) if sinr_values.size else None,
        "rateP50Bps": _json_number(float(np.percentile(rate_values, 50, method="linear"))) if rate_values.size else None,
        "stationCount": len(enabled),
        "totalPowerMw": _json_number(sum(dbm_to_mw(float(s["txPowerDbm"])) for s in enabled)),
    }
    points = []
    for i in range(count):
        ok = bool(valid[i])
        points.append({
            "xM": _json_number(xs[i]), "yM": _json_number(ys[i]), "zM": _json_number(rx_height),
            "areaM2": _json_number(areas[i]), "valid": ok,
            "servingStationId": serve_out[i] if ok and enabled else None,
            "rxDbm": _json_number(rx_out[i]) if ok and enabled else None,
            "sinrDb": _json_number(sinr_out[i]) if ok and enabled else None,
            "rateUpperBoundBps": _json_number(rate_out[i]) if ok else None,
            "covered": bool(covered[i]) if ok else False,
        })
    if progress:
        progress(1.0, "complete")
    return {
        "modelVersion": MODEL_VERSION,
        "inputHash": _hash(project, common=False),
        "commonInputHash": _hash(project, common=True),
        "grid": {"columns": columns, "rows": rows, "stepM": _json_number(step), "receiverHeightM": _json_number(rx_height)},
        "points": points,
        "stats": stats,
    }
