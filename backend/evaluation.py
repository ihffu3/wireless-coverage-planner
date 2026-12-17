"""Bounded, per-context caches for deterministic engineering-v1 evaluation.

The public API is intentionally independent from the engine module at import
time.  Engine helpers are imported lazily so ``engine.simulate`` can delegate
here without a module cycle.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from typing import Any, Callable

import numpy as np

from backend.geometry import (
    dbm_to_mw,
    free_space_path_loss_db,
    mw_to_dbm,
    points_inside_building,
    sector_gain_dbi,
    segment_crosses_building_points,
)
from backend.diagnostics import classify_coverage


DEFAULT_CACHE_BUDGET_BYTES = 128 * 1024 * 1024
_CHUNK_SIZE = 512


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    from backend.engine import ComputationCancelled

    if cancelled and cancelled():
        raise ComputationCancelled("simulation cancelled")


def _building_shape(building: dict) -> tuple:
    return tuple(float(building[key]) for key in
                 ("x", "y", "baseZ", "widthM", "depthM", "heightM", "yawDeg"))


class EvaluationContext:
    """Owns bounded geometry and single-station propagation caches."""

    def __init__(self, cache_budget_bytes: int = DEFAULT_CACHE_BUDGET_BYTES):
        if isinstance(cache_budget_bytes, bool) or not isinstance(cache_budget_bytes, int) or cache_budget_bytes < 0:
            raise ValueError("cache_budget_bytes must be a nonnegative integer")
        self.cache_budget_bytes = cache_budget_bytes
        self._cache: OrderedDict[tuple, tuple[Any, int]] = OrderedDict()
        self._current_bytes = 0
        self._peak_bytes = 0
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._layer = {
            "geometry": {"hits": 0, "misses": 0, "evictions": 0, "bytes": 0, "entries": 0},
            "stationResponse": {"hits": 0, "misses": 0, "evictions": 0, "bytes": 0, "entries": 0},
        }
        self._timing = {name: 0.0 for name in
                        ("grid", "preparation", "propagation", "scoring", "materialization")}
        self._materializations = 0

    @staticmethod
    def _nbytes(value: Any) -> int:
        if isinstance(value, np.ndarray):
            return int(value.nbytes)
        if isinstance(value, dict):
            return sum(EvaluationContext._nbytes(child) for child in value.values())
        if isinstance(value, (tuple, list)):
            return sum(EvaluationContext._nbytes(child) for child in value)
        return 0

    def _get(self, layer: str, key: tuple):
        cache_key = (layer, key)
        value = self._cache.get(cache_key)
        if value is None:
            self._misses += 1
            self._layer[layer]["misses"] += 1
            return None
        self._cache.move_to_end(cache_key)
        self._hits += 1
        self._layer[layer]["hits"] += 1
        return value[0]

    def _put(self, layer: str, key: tuple, value: Any) -> None:
        size = self._nbytes(value)
        if not size or size > self.cache_budget_bytes:
            return
        cache_key = (layer, key)
        previous = self._cache.pop(cache_key, None)
        if previous is not None:
            self._current_bytes -= previous[1]
            self._layer[layer]["bytes"] -= previous[1]
            self._layer[layer]["entries"] -= 1
        while self._cache and self._current_bytes + size > self.cache_budget_bytes:
            (old_layer, _), (_, old_size) = self._cache.popitem(last=False)
            self._current_bytes -= old_size
            self._layer[old_layer]["bytes"] -= old_size
            self._layer[old_layer]["entries"] -= 1
            self._layer[old_layer]["evictions"] += 1
            self._evictions += 1
        if self._current_bytes + size > self.cache_budget_bytes:
            return
        self._cache[cache_key] = (value, size)
        self._current_bytes += size
        self._peak_bytes = max(self._peak_bytes, self._current_bytes)
        self._layer[layer]["bytes"] += size
        self._layer[layer]["entries"] += 1

    def diagnostics(self) -> dict[str, Any]:
        return {
            "cacheBudgetBytes": self.cache_budget_bytes,
            "budgetBytes": self.cache_budget_bytes,
            "currentBytes": self._current_bytes,
            "peakBytes": self._peak_bytes,
            "hits": self._hits,
            "misses": self._misses,
            "evictions": self._evictions,
            "entries": len(self._cache),
            "perLayer": {name: dict(values) for name, values in self._layer.items()},
            "timingSeconds": dict(self._timing),
            "materializations": self._materializations,
            "cacheBytesScope": "exact NumPy array nbytes retained in the LRU; temporary blocks and returned output excluded",
        }

    def _geometry_key(self, scene: dict, radio: dict) -> tuple:
        # Geometry/mask is independent of display metadata and building order.
        shapes = tuple(sorted(_building_shape(building) for building in scene["buildings"]))
        return (float(scene["widthM"]), float(scene["heightM"]), float(radio["gridStepM"]),
                float(radio["receiverHeightM"]), shapes)

    def _geometry(self, scene: dict, radio: dict, cancelled, progress):
        key = self._geometry_key(scene, radio)
        if progress:
            progress(0.0, "grid")
        cached = self._get("geometry", key)
        if cached is not None:
            return cached
        started = time.perf_counter()
        width, height = float(scene["widthM"]), float(scene["heightM"])
        step, rx_height = float(radio["gridStepM"]), float(radio["receiverHeightM"])
        columns, rows = math.ceil(width / step), math.ceil(height / step)
        count = columns * rows
        if count > 100000:
            raise ValueError("grid exceeds the 100000 point limit")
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
        for begin in range(0, count, _CHUNK_SIZE):
            _check_cancelled(cancelled)
            end = min(begin + _CHUNK_SIZE, count)
            for building in scene["buildings"]:
                _check_cancelled(cancelled)
                valid[begin:end] &= ~points_inside_building(xs[begin:end], ys[begin:end], rx_height, building)
        value = {"columns": columns, "rows": rows, "count": count, "xs": xs, "ys": ys,
                 "areas": areas, "valid": valid, "receiverHeight": rx_height,
                 "step": step, "key": key}
        for array in (xs, ys, areas, valid):
            array.flags.writeable = False
        self._timing["grid"] += time.perf_counter() - started
        self._put("geometry", key, value)
        return value

    def _response_key(self, geometry_key: tuple, radio: dict, buildings: list, station: dict) -> tuple:
        antenna = station["antenna"]
        antenna_key = tuple((name, antenna[name]) for name in
                            ("kind", "gainDbi", "azimuthDeg", "downtiltDeg", "hpbwHDeg", "hpbwVDeg", "maxAttenuationDb"))
        building_key = tuple((*_building_shape(building), float(building["obstructionLossDb"]))
                             for building in buildings)
        return (geometry_key, float(radio["frequencyHz"]), radio["model"],
                float(radio["pathLossExponent"]), float(radio["referenceDistanceM"]),
                float(radio["receiverGainDbi"]), building_key,
                float(station["x"]), float(station["y"]), float(station["z"]),
                float(station["feederLossDb"]), antenna_key)

    def _compute_response(self, geometry: dict, radio: dict, buildings: list, station: dict, cancelled,
                          begin: int = 0, end: int | None = None):
        started = time.perf_counter()
        end = geometry["count"] if end is None else end
        count = end - begin
        rx_gain = float(radio["receiverGainDbi"])
        feeder = float(station["feederLossDb"])
        rx_height = geometry["receiverHeight"]
        gain_out = np.empty(count, dtype=float)
        path_out = np.empty(count, dtype=float)
        for local_begin in range(0, count, _CHUNK_SIZE):
            _check_cancelled(cancelled)
            local_end = min(local_begin + _CHUNK_SIZE, count)
            source_begin, source_end = begin + local_begin, begin + local_end
            local_x, local_y = geometry["xs"][source_begin:source_end], geometry["ys"][source_begin:source_end]
            n = local_end - local_begin
            dx, dy, dz = local_x - station["x"], local_y - station["y"], rx_height - station["z"]
            horizontal = np.hypot(dx, dy)
            distance = np.maximum(1.0, np.sqrt(horizontal * horizontal + dz * dz))
            if radio["model"] == "free-space":
                path_loss = 32.44 + 20.0 * math.log10(float(radio["frequencyHz"]) / 1e6) + 20.0 * np.log10(distance / 1000.0)
            else:
                d0 = float(radio["referenceDistanceM"])
                pl0 = free_space_path_loss_db(float(radio["frequencyHz"]), d0)
                path_loss = pl0 + 10.0 * float(radio["pathLossExponent"]) * np.log10(np.maximum(distance, d0) / d0)
                local_z = np.full(n, rx_height, dtype=float)
                for building in buildings:
                    _check_cancelled(cancelled)
                    crosses = segment_crosses_building_points(
                        (float(station["x"]), float(station["y"]), float(station["z"])),
                        local_x, local_y, local_z, building)
                    path_loss = path_loss + crosses * float(building["obstructionLossDb"])
            azimuth = np.degrees(np.arctan2(dx, dy)) % 360.0
            elevation = np.degrees(np.arctan2(dz, horizontal))
            antenna = station["antenna"]
            if antenna["kind"] == "omni":
                gain = np.full(n, float(antenna["gainDbi"]))
            else:
                az_diff = (azimuth - float(antenna["azimuthDeg"]) + 180.0) % 360.0 - 180.0
                el_diff = elevation + float(antenna["downtiltDeg"])
                cap = float(antenna["maxAttenuationDb"])
                ah = np.minimum(12.0 * (az_diff / float(antenna["hpbwHDeg"])) ** 2, cap)
                av = np.minimum(12.0 * (el_diff / float(antenna["hpbwVDeg"])) ** 2, cap)
                gain = float(antenna["gainDbi"]) - np.minimum(ah + av, cap)
            gain_out[local_begin:local_end] = gain
            path_out[local_begin:local_end] = path_loss
        self._timing["propagation"] += time.perf_counter() - started
        gain_out.flags.writeable = False
        path_out.flags.writeable = False
        return {"gain": gain_out, "pathLoss": path_out}

    def _station_response_block(self, geometry, radio, buildings, station, cancelled, begin, end,
                                full_response_seen: set):
        key = self._response_key(geometry["key"], radio, buildings, station)
        response = self._get("stationResponse", key)
        if response is not None:
            return response["gain"][begin:end], response["pathLoss"][begin:end]
        full_nbytes = geometry["count"] * 2 * np.dtype(float).itemsize
        if key not in full_response_seen and full_nbytes <= self.cache_budget_bytes:
            full_response_seen.add(key)
            response = self._compute_response(geometry, radio, buildings, station, cancelled)
            self._put("stationResponse", key, response)
            return response["gain"][begin:end], response["pathLoss"][begin:end]
        # A response too large for retention (or evicted during this score) is
        # recomputed only for the active bounded point block.
        full_response_seen.add(key)
        response = self._compute_response(geometry, radio, buildings, station, cancelled, begin, end)
        return response["gain"], response["pathLoss"]

    def _calculate(self, project: dict, cancelled=None, progress=None, materialize=False):
        from backend.engine import MODEL_VERSION, _hash, _json_number, _validate_project

        if progress:
            progress(0.0, "prepare")
        prep_started = time.perf_counter()
        grid_before = self._timing["grid"]
        scene, radio, buildings, all_stations, _ = _validate_project(project, cancelled=cancelled)
        enabled = sorted((station for station in all_stations if station["enabled"]), key=lambda station: station["id"])
        geometry = self._geometry(scene, radio, cancelled, progress)
        count = geometry["count"]
        xs, ys, areas, valid = (geometry[name] for name in ("xs", "ys", "areas", "valid"))
        noise_dbm = -174.0 + 10.0 * math.log10(float(radio["bandwidthHz"])) + float(radio["noiseFigureDb"])
        noise_mw = dbm_to_mw(noise_dbm)
        grid_delta = self._timing["grid"] - grid_before
        self._timing["preparation"] += max(0.0, time.perf_counter() - prep_started - grid_delta)
        score_started = time.perf_counter()
        propagation_before = self._timing["propagation"]
        rx_out = np.full(count, np.nan, dtype=float)
        sinr_out = np.full(count, np.nan, dtype=float)
        rate_out = np.full(count, np.nan, dtype=float)
        serve_out = np.full(count, None, dtype=object)
        full_response_seen = set()
        for begin in range(0, count, _CHUNK_SIZE):
            _check_cancelled(cancelled)
            end = min(begin + _CHUNK_SIZE, count)
            sl = slice(begin, end)
            n = end - begin
            if enabled:
                received_dbm = np.empty((len(enabled), n), dtype=float)
                for index, station in enumerate(enabled):
                    _check_cancelled(cancelled)
                    gain, path_loss = self._station_response_block(
                        geometry, radio, buildings, station, cancelled, begin, end, full_response_seen)
                    # Preserve the original float-operation order exactly; the
                    # cached response stores tx=0 gain and path-loss components.
                    received_dbm[index] = (float(station["txPowerDbm"]) + gain
                                           + float(radio["receiverGainDbi"])
                                           - float(station["feederLossDb"]) - path_loss)
                serving_index = np.argmax(received_dbm, axis=0)
                serving_dbm = received_dbm[serving_index, np.arange(n)]
                serving_mw = np.power(10.0, serving_dbm / 10.0)
                interference_mw = np.power(10.0, received_dbm / 10.0)
                interference_mw[serving_index, np.arange(n)] = 0.0
                interference_plus_noise = np.sum(interference_mw, axis=0) + noise_mw
                sinr = serving_mw / interference_plus_noise
                sinr_db = 10.0 * np.log10(sinr)
                rate = float(radio["bandwidthHz"]) * np.log2(1.0 + sinr)
                rx_out[sl] = serving_dbm
                sinr_out[sl] = sinr_db
                rate_out[sl] = rate
                serving_ids = np.asarray([station["id"] for station in enabled], dtype=object)
                serve_out[sl] = serving_ids[serving_index]
            else:
                rate_out[sl] = 0.0
            if progress:
                progress(end / count if count else 1.0, "simulate")
        _check_cancelled(cancelled)
        coverage_classes, covered, blind_spots = classify_coverage(
            valid, rx_out, sinr_out, areas, bool(enabled),
            float(radio["rxThresholdDbm"]), float(radio["sinrThresholdDb"]),
        )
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
            "totalPowerMw": _json_number(sum(dbm_to_mw(float(station["txPowerDbm"])) for station in enabled)),
            "blindSpots": blind_spots,
        }
        propagation_delta = self._timing["propagation"] - propagation_before
        self._timing["scoring"] += max(0.0, time.perf_counter() - score_started - propagation_delta)
        output = None
        if materialize:
            started = time.perf_counter()
            points = []
            for begin in range(0, count, _CHUNK_SIZE):
                _check_cancelled(cancelled)
                end = min(begin + _CHUNK_SIZE, count)
                for index in range(begin, end):
                    ok = bool(valid[index])
                    points.append({
                        "xM": _json_number(xs[index]), "yM": _json_number(ys[index]),
                        "zM": _json_number(geometry["receiverHeight"]), "areaM2": _json_number(areas[index]),
                        "valid": ok,
                        "servingStationId": serve_out[index] if ok and enabled else None,
                        "rxDbm": _json_number(rx_out[index]) if ok and enabled else None,
                        "sinrDb": _json_number(sinr_out[index]) if ok and enabled else None,
                        "rateUpperBoundBps": _json_number(rate_out[index]) if ok else None,
                        "covered": bool(covered[index]) if ok else False,
                        "coverageClass": str(coverage_classes[index]),
                    })
            _check_cancelled(cancelled)
            output = {
                "modelVersion": MODEL_VERSION,
                "inputHash": _hash(project, common=False),
                "commonInputHash": _hash(project, common=True),
                "grid": {"columns": geometry["columns"], "rows": geometry["rows"],
                         "stepM": _json_number(geometry["step"]),
                         "receiverHeightM": _json_number(geometry["receiverHeight"])},
                "points": points, "stats": stats,
            }
            self._timing["materialization"] += time.perf_counter() - started
            self._materializations += 1
            if progress:
                progress(1.0, "complete")
        return stats if not materialize else output

    def score(self, project: dict, cancelled: Callable[[], bool] | None = None,
              progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
        """Return only summary statistics without building receiver-point JSON."""
        return self._calculate(project, cancelled, progress, materialize=False)

    def materialize(self, project: dict, cancelled: Callable[[], bool] | None = None,
                    progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
        """Return the same complete response shape as the legacy simulate API."""
        return self._calculate(project, cancelled, progress, materialize=True)
