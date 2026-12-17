"""Hand-checkable acceptance tests for the deterministic engineering model."""

import copy
import math

import numpy as np
import pytest

from backend.engine import ComputationCancelled, input_hash, common_hash, simulate
from backend.geometry import (
    dbm_to_mw,
    mw_to_dbm,
    free_space_path_loss_db,
    sector_gain_dbi,
    segment_crosses_building,
)


def project(width=1.0, height=1.0, step=1.0, stations=None, buildings=None, **radio):
    config = {
        "frequencyHz": 2.4e9,
        "bandwidthHz": 20e6,
        "noiseFigureDb": 7.0,
        "receiverGainDbi": 0.0,
        "gridStepM": step,
        "receiverHeightM": 1.5,
        "rxThresholdDbm": -95.0,
        "sinrThresholdDb": 5.0,
        "model": "free-space",
        "pathLossExponent": 2.7,
        "referenceDistanceM": 1.0,
    }
    config.update(radio)
    return {
        "id": "p", "name": "fixture", "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z",
        "scene": {"widthM": width, "heightM": height, "buildings": buildings or [],
                  "stations": stations or [], "candidates": []},
        "radioConfig": config,
    }


def station(station_id="s1", x=0.5, y=0.5, z=1.5, power=0.0, antenna=None, enabled=True):
    return {"id": station_id, "name": station_id, "x": x, "y": y, "z": z,
            "enabled": enabled, "txPowerDbm": power, "feederLossDb": 0.0,
            "antenna": antenna or {"kind": "omni", "gainDbi": 0.0, "azimuthDeg": 0.0,
                                   "downtiltDeg": 0.0, "hpbwHDeg": 60.0,
                                   "hpbwVDeg": 30.0, "maxAttenuationDb": 30.0}}


def building(**overrides):
    value = {"id": "b", "name": "building", "x": 1.5, "y": 0.5, "baseZ": 0.0,
             "widthM": 1.0, "depthM": 1.0, "heightM": 4.0, "yawDeg": 0.0,
             "obstructionLossDb": 15.0}
    value.update(overrides)
    return value


def test_hand_calculated_free_space_and_dbm_conversions():
    assert free_space_path_loss_db(2.4e9, 1000.0) == pytest.approx(100.0442, abs=0.01)
    assert free_space_path_loss_db(2.4e9, 2000.0) - free_space_path_loss_db(2.4e9, 1000.0) == pytest.approx(6.0206, abs=1e-4)
    assert dbm_to_mw(0.0) == pytest.approx(1.0)
    assert dbm_to_mw(10.0) == pytest.approx(10.0)
    assert mw_to_dbm(1.0) == pytest.approx(0.0)
    assert mw_to_dbm(10.0) == pytest.approx(10.0)


def test_three_dbm_more_transmit_power_adds_three_db_at_same_receiver():
    low = simulate(project(stations=[station(power=20.0)]))["points"][0]["rxDbm"]
    high = simulate(project(stations=[station(power=23.0)]))["points"][0]["rxDbm"]
    assert high - low == pytest.approx(3.0, abs=1e-10)


def test_noise_and_equal_signal_interference_match_hand_calculation():
    noise_dbm = -174.0 + 10.0 * math.log10(20e6) + 7.0
    assert noise_dbm == pytest.approx(-93.9897, abs=0.001)
    # Two -60 dBm signals, one treated as signal and one as interference.
    sinr_db = 10.0 * math.log10(dbm_to_mw(-60.0) / (dbm_to_mw(-60.0) + dbm_to_mw(-100.0)))
    assert sinr_db == pytest.approx(-0.000434, abs=0.00002)
    bandwidth = 10.0 ** ((-100.0 + 174.0 - 7.0) / 10.0)
    tx = -60.0 + free_space_path_loss_db(2.4e9, 1.0)
    measured = simulate(project(bandwidthHz=bandwidth,
                                stations=[station("a", power=tx), station("b", power=tx)]))
    assert measured["points"][0]["sinrDb"] == pytest.approx(sinr_db, abs=1e-9)


def test_sector_wrap_and_positive_downtilt_direction():
    antenna = {"kind": "sector", "gainDbi": 10.0, "azimuthDeg": 0.0,
               "downtiltDeg": 10.0, "hpbwHDeg": 10.0, "hpbwVDeg": 10.0,
               "maxAttenuationDb": 30.0}
    assert sector_gain_dbi(antenna, 359.0, -10.0) == pytest.approx(10.0 - 12.0 * (1.0 / 10.0) ** 2)
    # A positive down-tilt points below horizontal (negative elevation).
    assert sector_gain_dbi(antenna, 0.0, -10.0) > sector_gain_dbi(antenna, 0.0, 10.0)


def test_rotated_box_strict_crossing_tangency_and_roof_skip():
    box = building(x=0.0, y=0.0, widthM=2.0, depthM=1.0, yawDeg=45.0)
    assert segment_crosses_building((-2.0, 0.0, 1.0), (2.0, 0.0, 1.0), box)
    assert not segment_crosses_building((-2.0, 1.0606601718, 1.0), (2.0, 1.0606601718, 1.0), box)
    assert not segment_crosses_building((-2.0, 0.0, 5.0), (2.0, 0.0, 5.0), box)


def test_grid_edge_area_and_output_schema_are_finite_json_values():
    result = simulate(project(width=1.5, height=1.0, stations=[station()]))
    assert result["grid"] == {"columns": 2, "rows": 1, "stepM": 1.0, "receiverHeightM": 1.5}
    assert [(p["xM"], p["areaM2"]) for p in result["points"]] == [(0.5, 1.0), (1.25, 0.5)]
    assert result["stats"]["validAreaM2"] == pytest.approx(1.5)
    for point in result["points"]:
        assert all(value is None or math.isfinite(value) for value in point.values() if isinstance(value, (int, float)))


def test_two_equal_stations_tie_by_id_and_rate_at_zero_db_is_bandwidth():
    result = simulate(project(stations=[station("z"), station("a")]))
    p = result["points"][0]
    assert p["servingStationId"] == "a"
    assert p["sinrDb"] == pytest.approx(0.0, abs=0.01)
    assert p["rateUpperBoundBps"] == pytest.approx(20e6, rel=0.01)


def test_very_weak_interferer_is_not_lost_to_subtractive_cancellation():
    strong = station("strong", power=60.0, antenna={"kind": "omni", "gainDbi": 40.0,
                     "azimuthDeg": 0.0, "downtiltDeg": 0.0, "hpbwHDeg": 60.0,
                     "hpbwVDeg": 30.0, "maxAttenuationDb": 30.0})
    weak = station("weak", power=-30.0, antenna={"kind": "omni", "gainDbi": -30.0,
                   "azimuthDeg": 0.0, "downtiltDeg": 0.0, "hpbwHDeg": 60.0,
                   "hpbwVDeg": 30.0, "maxAttenuationDb": 30.0})
    p = project(stations=[strong, weak], receiverGainDbi=40.0)
    point = simulate(p)["points"][0]
    noise = dbm_to_mw(-174 + 10 * math.log10(20e6) + 7)
    signal = dbm_to_mw(point["rxDbm"])
    interference = dbm_to_mw(-30 - 30 + 40 - free_space_path_loss_db(2.4e9, 1.0))
    assert point["servingStationId"] == "strong"
    assert point["sinrDb"] == pytest.approx(10 * math.log10(signal / (interference + noise)), abs=1e-7)


def test_no_stations_and_complete_building_mask_have_explicit_empty_states():
    no_stations = simulate(project())
    assert no_stations["stats"]["status"] == "no-stations"
    assert no_stations["points"][0]["servingStationId"] is None
    assert no_stations["points"][0]["rxDbm"] is None
    assert no_stations["points"][0]["rateUpperBoundBps"] == 0.0
    masked = simulate(project(buildings=[building(x=0.5, y=0.5, widthM=1.0, depthM=1.0)]))
    assert masked["stats"]["status"] == "no-valid-points"
    assert masked["stats"]["coverageRatio"] is None
    assert masked["points"][0]["valid"] is False


def test_obstruction_applies_once_and_free_space_mode_ignores_buildings():
    p = project(width=3.0, stations=[station(x=0.5)], buildings=[building(x=1.5)])
    free = simulate(p)
    assert free["points"][0]["rxDbm"] is not None
    p["radioConfig"]["model"] = "log-distance"
    p["radioConfig"]["pathLossExponent"] = 2.0
    blocked = simulate(p)
    # center (1.5,.5) lies inside building and is masked; far point's ray crosses once.
    far = blocked["points"][-1]
    clear_p = copy.deepcopy(p)
    clear_p["scene"]["buildings"] = []
    clear = simulate(clear_p)["points"][-1]
    assert clear["valid"] and far["valid"]
    assert clear["rxDbm"] - far["rxDbm"] == pytest.approx(15.0, abs=0.02)


def test_each_crossed_building_adds_its_loss_once():
    p = project(width=4.0, stations=[station(x=0.5)], buildings=[
        building(id="b1", x=1.5, obstructionLossDb=10.0),
        building(id="b2", x=2.5, obstructionLossDb=20.0),
    ], model="log-distance", pathLossExponent=2.0)
    blocked = simulate(p)["points"][-1]
    p["scene"]["buildings"] = []
    clear = simulate(p)["points"][-1]
    assert clear["rxDbm"] - blocked["rxDbm"] == pytest.approx(30.0, abs=0.02)


def test_hashes_ignore_metadata_and_names_but_track_parameters_and_canonical_order():
    a = project(width=3.0, stations=[station("s1")], buildings=[building()])
    b = copy.deepcopy(a)
    b["name"] = "renamed"
    b["revision"] = 99
    b["createdAt"] = "different"
    b["scene"]["stations"][0]["name"] = "different"
    b["scene"]["buildings"][0]["name"] = "different"
    assert input_hash(a) == input_hash(b)
    assert common_hash(a) == common_hash(b)
    c = copy.deepcopy(a)
    c["scene"]["stations"].append(station("s2"))
    assert input_hash(c) != input_hash(a)
    assert common_hash(c) == common_hash(a)
    c["radioConfig"]["bandwidthHz"] *= 2
    assert common_hash(c) != common_hash(a)


def test_input_hash_is_independent_of_order_for_id_keyed_objects():
    p = project(width=3.0, stations=[station("b"), station("a")],
                buildings=[building(id="b1", x=1.5), building(id="b2", x=2.5)])
    q = copy.deepcopy(p)
    q["scene"]["stations"].reverse()
    q["scene"]["buildings"].reverse()
    assert input_hash(p) == input_hash(q)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0])
def test_invalid_bandwidth_and_nonfinite_input_are_rejected(bad):
    p = project(bandwidthHz=bad)
    with pytest.raises((ValueError, TypeError)):
        simulate(p)


def test_candidate_inside_building_and_duplicate_power_levels_are_rejected():
    p = project(width=3.0, buildings=[building(x=1.5)], stations=[])
    p["scene"]["candidates"] = [{"id": "c", "name": "candidate", "x": 1.5, "y": 0.5,
                                   "z": 1.5, "allowedPowerDbm": [0.0], "cost": 1.0}]
    with pytest.raises(ValueError, match="inside a building"):
        simulate(p)
    p["scene"]["buildings"] = []
    p["scene"]["candidates"][0]["allowedPowerDbm"] = [0.0, 0.0]
    with pytest.raises(ValueError, match="unique values"):
        simulate(p)


def test_cancellation_is_checked_during_chunked_work_and_progress_is_real():
    p = project(width=30.0, height=30.0, stations=[station()])
    progress = []
    with pytest.raises(ComputationCancelled):
        simulate(p, progress=lambda value, stage: progress.append((value, stage)), cancelled=lambda: True)
    assert progress and progress[-1][0] == 0.0


def test_independent_scalar_reference_matches_vectorized_received_power_and_sinr():
    p = project(width=2.0, height=1.0,
                stations=[station("b", x=0.5, power=20.0), station("a", x=1.5, power=17.0)],
                model="log-distance", pathLossExponent=2.2, referenceDistanceM=1.0)
    result = simulate(p)
    # Independent scalar reference for each center; omni, no buildings, common noise.
    noise_mw = dbm_to_mw(-174.0 + 10.0 * math.log10(20e6) + 7.0)
    for point, x in zip(result["points"], (0.5, 1.5)):
        rx = []
        for s in p["scene"]["stations"]:
            d = max(1.0, math.sqrt((x - s["x"]) ** 2 + (0.5 - s["y"]) ** 2))
            loss = free_space_path_loss_db(2.4e9, 1.0) + 22.0 * math.log10(d)
            rx.append((s["id"], s["txPowerDbm"] - loss))
        rx.sort(key=lambda pair: (-pair[1], pair[0]))
        expected_sinr = dbm_to_mw(rx[0][1]) / (dbm_to_mw(rx[1][1]) + noise_mw)
        assert point["servingStationId"] == rx[0][0]
        assert point["rxDbm"] == pytest.approx(rx[0][1], abs=1e-8)
        assert point["sinrDb"] == pytest.approx(10.0 * math.log10(expected_sinr), abs=1e-8)


def test_point_limit_is_explicitly_rejected():
    with pytest.raises(ValueError, match="100000"):
        simulate(project(width=501.0, height=200.0, step=1.0))
