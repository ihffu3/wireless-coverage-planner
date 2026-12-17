"""Small geometry and radio primitives shared by the engine."""

from __future__ import annotations

import math
from typing import Any, Iterable


def dbm_to_mw(value_dbm: float) -> float:
    return 10.0 ** (float(value_dbm) / 10.0)


def mw_to_dbm(value_mw: float) -> float:
    if value_mw <= 0.0:
        return -math.inf
    return 10.0 * math.log10(float(value_mw))


def free_space_path_loss_db(frequency_hz: float, distance_m: float) -> float:
    """Free-space loss with the model's 1 m lower distance bound."""
    distance_m = max(1.0, float(distance_m))
    frequency_mhz = float(frequency_hz) / 1e6
    return 32.44 + 20.0 * math.log10(frequency_mhz) + 20.0 * math.log10(distance_m / 1000.0)


def _angle_delta_deg(angle: float, center: float) -> float:
    return (angle - center + 180.0) % 360.0 - 180.0


def sector_gain_dbi(antenna: dict[str, Any], azimuth_deg: float, elevation_deg: float) -> float:
    """Evaluate the documented clipped parabolic sector approximation."""
    if antenna["kind"] == "omni":
        return float(antenna["gainDbi"])
    cap = float(antenna["maxAttenuationDb"])
    hdiff = _angle_delta_deg(float(azimuth_deg), float(antenna["azimuthDeg"]))
    target_elevation = -float(antenna["downtiltDeg"])
    vdiff = float(elevation_deg) - target_elevation
    ah = min(12.0 * (hdiff / float(antenna["hpbwHDeg"])) ** 2, cap)
    av = min(12.0 * (vdiff / float(antenna["hpbwVDeg"])) ** 2, cap)
    return float(antenna["gainDbi"]) - min(ah + av, cap)


def point_inside_building(x: float, y: float, z: float, building: dict[str, Any]) -> bool:
    """Strict interior test for a point against a yaw-rotated cuboid."""
    yaw = math.radians(float(building["yawDeg"]))
    dx, dy = float(x) - float(building["x"]), float(y) - float(building["y"])
    local_x = math.cos(yaw) * dx + math.sin(yaw) * dy
    local_y = -math.sin(yaw) * dx + math.cos(yaw) * dy
    return (abs(local_x) < float(building["widthM"]) / 2.0
            and abs(local_y) < float(building["depthM"]) / 2.0
            and float(building["baseZ"]) < float(z) < float(building["baseZ"]) + float(building["heightM"]))


def points_inside_building(xs: Iterable[float], ys: Iterable[float], z: float,
                           building: dict[str, Any]):
    """Vectorized strict interior test for a horizontal receiver plane."""
    import numpy as np

    xs, ys = np.asarray(xs), np.asarray(ys)
    yaw = math.radians(float(building["yawDeg"]))
    dx, dy = xs - float(building["x"]), ys - float(building["y"])
    local_x = math.cos(yaw) * dx + math.sin(yaw) * dy
    local_y = -math.sin(yaw) * dx + math.cos(yaw) * dy
    return ((np.abs(local_x) < float(building["widthM"]) / 2.0)
            & (np.abs(local_y) < float(building["depthM"]) / 2.0)
            & (float(building["baseZ"]) < float(z) < float(building["baseZ"]) + float(building["heightM"])))


def segment_crosses_building(start: tuple[float, float, float], end: tuple[float, float, float],
                             building: dict[str, Any]) -> bool:
    """True only when a segment has positive length strictly inside a cuboid."""
    yaw = math.radians(float(building["yawDeg"]))
    c, s = math.cos(yaw), math.sin(yaw)

    def local(point):
        dx, dy = point[0] - float(building["x"]), point[1] - float(building["y"])
        return (c * dx + s * dy, -s * dx + c * dy, point[2])

    a, b = local(start), local(end)
    half = (float(building["widthM"]) / 2.0, float(building["depthM"]) / 2.0)
    lows = (-half[0], -half[1], float(building["baseZ"]))
    highs = (half[0], half[1], float(building["baseZ"]) + float(building["heightM"]))
    enter, leave = 0.0, 1.0
    for axis in range(3):
        origin, delta = a[axis], b[axis] - a[axis]
        if abs(delta) <= 1e-15:
            if not (lows[axis] < origin < highs[axis]):
                return False
            continue
        t0, t1 = (lows[axis] - origin) / delta, (highs[axis] - origin) / delta
        if t0 > t1:
            t0, t1 = t1, t0
        enter, leave = max(enter, t0), min(leave, t1)
        if leave - enter <= 1e-12:
            return False
    return leave - enter > 1e-12


def segment_crosses_building_points(start: tuple[float, float, float], xs, ys, zs,
                                    building: dict[str, Any]):
    """Vectorized segment/cuboid intersection for many endpoints."""
    import numpy as np

    xs, ys, zs = np.asarray(xs), np.asarray(ys), np.asarray(zs)
    yaw = math.radians(float(building["yawDeg"]))
    c, s = math.cos(yaw), math.sin(yaw)

    def local_xy(x, y):
        dx, dy = x - float(building["x"]), y - float(building["y"])
        return c * dx + s * dy, -s * dx + c * dy

    ax, ay = local_xy(float(start[0]), float(start[1]))
    bx, by = local_xy(xs, ys)
    origins = (np.full(xs.shape, ax), np.full(xs.shape, ay), np.full(xs.shape, float(start[2])))
    deltas = (bx - ax, by - ay, zs - float(start[2]))
    lows = (-float(building["widthM"]) / 2.0, -float(building["depthM"]) / 2.0, float(building["baseZ"]))
    highs = (float(building["widthM"]) / 2.0, float(building["depthM"]) / 2.0,
             float(building["baseZ"]) + float(building["heightM"]))
    enter = np.zeros(xs.shape, dtype=float)
    leave = np.ones(xs.shape, dtype=float)
    possible = np.ones(xs.shape, dtype=bool)
    for axis in range(3):
        origin, delta = origins[axis], deltas[axis]
        parallel = np.abs(delta) <= 1e-15
        possible &= ~(parallel & ((origin <= lows[axis]) | (origin >= highs[axis])))
        with np.errstate(divide="ignore", invalid="ignore"):
            t0 = (lows[axis] - origin) / delta
            t1 = (highs[axis] - origin) / delta
        lo, hi = np.minimum(t0, t1), np.maximum(t0, t1)
        enter = np.maximum(enter, np.where(parallel, 0.0, lo))
        leave = np.minimum(leave, np.where(parallel, 1.0, hi))
        possible &= leave - enter > 1e-12
    return possible & (leave - enter > 1e-12)
