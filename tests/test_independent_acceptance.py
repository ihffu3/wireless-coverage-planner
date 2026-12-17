"""Independent acceptance references for model/optimizer contracts.

These deliberately use scalar equations and a local lexicographic comparator,
not the optimizer's private scoring helpers.
"""

import copy
import itertools
import json
import math

import pytest

from backend.engine import common_hash, input_hash, simulate
from backend.optimizer import optimize


def _antenna(azimuth=0.0, downtilt=0.0, gain=2.0, hpbw_h=360.0, hpbw_v=180.0, cap=30.0):
    return {"kind": "omni" if hpbw_h == 360.0 and hpbw_v == 180.0 else "sector",
            "gainDbi": gain, "azimuthDeg": azimuth, "downtiltDeg": downtilt,
            "hpbwHDeg": hpbw_h, "hpbwVDeg": hpbw_v, "maxAttenuationDb": cap}


def _station(sid, x, y, z=2.0, power=0.0, enabled=True, antenna=None):
    return {"id": sid, "name": sid, "x": float(x), "y": float(y), "z": float(z),
            "enabled": enabled, "txPowerDbm": float(power), "feederLossDb": 0.0,
            "antenna": antenna or _antenna()}


def _base_project(width=4.0, height=1.0, step=1.0, stations=None, buildings=None, candidates=None,
                  **radio_changes):
    radio = {"frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
             "receiverGainDbi": 0.0, "gridStepM": step, "receiverHeightM": 1.5,
             "rxThresholdDbm": -85.0, "sinrThresholdDb": -5.0, "model": "free-space",
             "pathLossExponent": 2.0, "referenceDistanceM": 1.0}
    radio.update(radio_changes)
    return {"id": "independent", "name": "fixture", "schemaVersion": 1, "revision": 0,
            "createdAt": "2026-10-01T00:00:00Z", "updatedAt": "2026-10-01T00:00:00Z",
            "scene": {"widthM": width, "heightM": height, "buildings": buildings or [],
                      "stations": stations or [], "candidates": candidates or []},
            "radioConfig": radio}


def _percentile_linear(values, fraction):
    values = sorted(values)
    if len(values) == 1:
        return values[0]
    position = fraction * (len(values) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    return values[low] + (position - low) * (values[high] - values[low])


def _scalar_simulation(project, stations):
    """Independent scalar reference for a small, unobstructed free-space grid."""
    scene, radio = project["scene"], project["radioConfig"]
    cols, rows = math.ceil(scene["widthM"] / radio["gridStepM"]), math.ceil(scene["heightM"] / radio["gridStepM"])
    noise_mw = 10.0 ** ((-174.0 + 10.0 * math.log10(radio["bandwidthHz"])
                          + radio["noiseFigureDb"]) / 10.0)
    raw, rx_values, sinr_values, rates = [], [], [], []
    for row in range(rows):
        y0, y1 = row * radio["gridStepM"], min((row + 1) * radio["gridStepM"], scene["heightM"])
        y = (y0 + y1) / 2.0
        for col in range(cols):
            x0, x1 = col * radio["gridStepM"], min((col + 1) * radio["gridStepM"], scene["widthM"])
            x = (x0 + x1) / 2.0
            area = (x1 - x0) * (y1 - y0)
            received = []
            for station in stations:
                if not station["enabled"]:
                    continue
                distance = max(1.0, math.sqrt((x - station["x"]) ** 2 + (y - station["y"]) ** 2
                                               + (radio["receiverHeightM"] - station["z"]) ** 2))
                path_loss = (32.44 + 20.0 * math.log10(radio["frequencyHz"] / 1e6)
                             + 20.0 * math.log10(distance / 1000.0))
                rx_dbm = (station["txPowerDbm"] + station["antenna"]["gainDbi"]
                          + radio["receiverGainDbi"] - station["feederLossDb"] - path_loss)
                received.append((rx_dbm, station["id"]))
            point = {"xM": x, "yM": y, "areaM2": area}
            if received:
                serving = min(received, key=lambda value: (-value[0], value[1]))
                signal_mw = 10.0 ** (serving[0] / 10.0)
                interference_mw = sum(10.0 ** (rx / 10.0) for rx, sid in received if sid != serving[1])
                sinr = signal_mw / (interference_mw + noise_mw)
                sinr_db = 10.0 * math.log10(sinr)
                rate = radio["bandwidthHz"] * math.log2(1.0 + sinr)
                point.update({"servingStationId": serving[1], "rxDbm": serving[0],
                              "sinrDb": sinr_db, "rateUpperBoundBps": rate,
                              "covered": serving[0] >= radio["rxThresholdDbm"]
                              and sinr_db >= radio["sinrThresholdDb"]})
                rx_values.append(serving[0])
                sinr_values.append(sinr_db)
                rates.append(rate)
            else:
                point.update({"servingStationId": None, "rxDbm": None, "sinrDb": None,
                              "rateUpperBoundBps": 0.0, "covered": False})
            raw.append(point)
    return raw


def _independent_better(left, right, tolerance=1e-9):
    """Contract ordering coded independently from backend.optimizer._better."""
    lc = -1.0 if left["coverage"] is None else left["coverage"]
    rc = -1.0 if right["coverage"] is None else right["coverage"]
    if abs(lc - rc) > tolerance:
        return lc > rc
    ls = -math.inf if left["sinrP10"] is None else left["sinrP10"]
    rs = -math.inf if right["sinrP10"] is None else right["sinrP10"]
    if abs(ls - rs) > 1e-9:
        return ls > rs
    if abs(left["powerMw"] - right["powerMw"]) > 1e-9:
        return left["powerMw"] < right["powerMw"]
    if abs(left["cost"] - right["cost"]) > 1e-9:
        return left["cost"] < right["cost"]
    return (left["ids"], left["powers"]) < (right["ids"], right["powers"])


def _scalar_candidate_entry(project, candidate_map, placements):
    stations = [_station(cid, candidate_map[cid]["x"], candidate_map[cid]["y"],
                         candidate_map[cid]["z"], power) for cid, power in placements]
    points = _scalar_simulation(project, stations)
    valid_area = sum(point["areaM2"] for point in points)
    covered_area = sum(point["areaM2"] for point in points if point["covered"])
    rx = [point["rxDbm"] for point in points if point["rxDbm"] is not None]
    sinr = [point["sinrDb"] for point in points if point["sinrDb"] is not None]
    return {"coverage": covered_area / valid_area if valid_area else None,
            "sinrP10": _percentile_linear(sinr, 0.10) if sinr else None,
            "powerMw": sum(10.0 ** (power / 10.0) for _, power in placements),
            "cost": sum(candidate_map[cid]["cost"] for cid, _ in placements),
            "ids": tuple(cid for cid, _ in placements),
            "powers": tuple(power for _, power in placements),
            "rxP10": _percentile_linear(rx, 0.10) if rx else None}


def test_small_vector_grid_matches_independent_scalar_with_height_interference_and_partial_mask_area():
    building = {"id": "b", "name": "mask", "x": 1.25, "y": 0.5, "baseZ": 1.0,
                "widthM": 0.2, "depthM": 0.4, "heightM": 2.0, "yawDeg": 0.0,
                "obstructionLossDb": 18.0}
    stations = [_station("north", 0.5, 0.5, z=3.5, power=20.0),
                _station("south", 1.0, 0.5, z=2.0, power=10.0)]
    project = _base_project(width=1.5, height=1.2, step=1.0, stations=stations,
                            buildings=[building], receiverHeightM=1.5)
    actual = simulate(project)
    reference = _scalar_simulation(project, stations)
    assert actual["stats"]["validAreaM2"] == pytest.approx(1.3)
    assert actual["stats"]["coveredAreaM2"] == pytest.approx(sum(p["areaM2"] for p in reference if p["covered"] and
                                                                    not (p["xM"] == 1.25 and p["yM"] == 0.5)))
    assert actual["stats"]["coverageRatio"] == pytest.approx(actual["stats"]["coveredAreaM2"] / 1.3)
    valid_actual = [point for point in actual["points"] if point["valid"]]
    valid_reference = [point for point in reference if not (point["xM"] == 1.25 and point["yM"] == 0.5)]
    assert len(valid_actual) == len(valid_reference) == 3
    for got, expected in zip(valid_actual, valid_reference):
        assert got["servingStationId"] == expected["servingStationId"]
        assert got["rxDbm"] == pytest.approx(expected["rxDbm"], abs=1e-9)
        assert got["sinrDb"] == pytest.approx(expected["sinrDb"], abs=1e-9)
        assert got["rateUpperBoundBps"] == pytest.approx(expected["rateUpperBoundBps"], rel=1e-10)
    masked = next(point for point in actual["points"] if not point["valid"])
    assert masked["areaM2"] == pytest.approx(0.5)
    assert masked["rxDbm"] is None and masked["sinrDb"] is None and masked["rateUpperBoundBps"] is None


def test_sector_wraparound_is_equivalent_at_one_and_359_degrees_in_full_simulation():
    project_a = _base_project(width=3.0, height=3.0, step=3.0,
                              stations=[_station("s", 1.491273, 1.0, z=4.0,
                                                 antenna=_antenna(azimuth=359.0, downtilt=12.0,
                                                                 gain=8.0, hpbw_h=30.0, hpbw_v=40.0))])
    project_b = copy.deepcopy(project_a)
    project_b["scene"]["stations"][0]["x"] = 1.508727
    project_b["scene"]["stations"][0]["antenna"]["azimuthDeg"] = 1.0
    result_a, result_b = simulate(project_a), simulate(project_b)
    assert len(result_a["points"]) == len(result_b["points"]) == 1
    assert result_a["points"][0]["rxDbm"] == pytest.approx(result_b["points"][0]["rxDbm"], abs=0.002)


def test_disabled_station_changes_input_hash_but_not_physics_and_candidates_only_change_full_hash():
    active = _base_project(stations=[_station("a", 0.5, 0.5, power=10.0)])
    with_disabled = copy.deepcopy(active)
    with_disabled["scene"]["stations"].append(_station("disabled", 3.5, 0.5, power=60.0, enabled=False))
    assert input_hash(with_disabled) != input_hash(active)
    assert common_hash(with_disabled) == common_hash(active)
    assert simulate(with_disabled)["points"] == simulate(active)["points"]
    candidate = {"id": "future", "name": "future", "x": 3.5, "y": 0.5, "z": 2.0,
                 "allowedPowerDbm": [0.0, 10.0], "cost": 1.0}
    with_candidate = copy.deepcopy(active)
    with_candidate["scene"]["candidates"] = [candidate]
    assert input_hash(with_candidate) != input_hash(active)
    assert common_hash(with_candidate) == common_hash(active)


def test_four_candidate_two_power_optimizer_against_scalar_exhaustive_reference(capsys):
    candidates = [{"id": f"site-{index}", "name": f"site-{index}", "x": index + 0.5,
                  "y": 0.5, "z": 2.0, "allowedPowerDbm": [0.0, 10.0],
                  "cost": float(index + 1)} for index in range(4)]
    baseline = _station("site-0", 0.5, 0.5, power=0.0)
    project = _base_project(stations=[baseline], candidates=candidates)
    settings = {"baselineId": "baseline", "maxStations": 2, "maxEvaluations": 300,
                "timeLimitSeconds": 10.0, "coverageTarget": 1.0, "tolerance": 1e-9}
    candidate_map = {candidate["id"]: candidate for candidate in candidates}

    placements = [()]
    for count in (1, 2):
        for selected in itertools.combinations(candidates, count):
            for powers in itertools.product(*(candidate["allowedPowerDbm"] for candidate in selected)):
                placements.append(tuple((candidate["id"], power) for candidate, power in zip(selected, powers)))
    reference = None
    for placement in placements:
        entry = _scalar_candidate_entry(project, candidate_map, placement)
        if reference is None or _independent_better(entry, reference):
            reference = entry

    result = optimize(project, settings)
    actual_placements = tuple(sorted((station["id"], station["txPowerDbm"]) for station in result["stations"]))
    actual = _scalar_candidate_entry(project, candidate_map, actual_placements)
    capture = capsys.readouterr()
    print(f"enumerated={len(placements)} reference={reference['ids']}@{reference['powers']} "
          f"coverage={reference['coverage']:.6f} actual={actual['ids']}@{actual['powers']} "
          f"coverage={actual['coverage']:.6f} coverage_gap={reference['coverage'] - actual['coverage']:.6f} "
          f"sinr_p10_gap={reference['sinrP10'] - actual['sinrP10']:.6f}dB "
          f"power_gap={reference['powerMw'] - actual['powerMw']:.6f}mW "
          f"cost_gap={reference['cost'] - actual['cost']:.6f}; "
          f"engine_trace={len(result['bestSoFarTrace'])} captured={capture.out.strip()!r}")
    assert len(placements) == 33
    assert result["evaluations"] <= settings["maxEvaluations"]
    assert result["feasible"] is True and result["baselineFeasible"] is True
    assert result["fairComparison"] is True
    assert result["result"]["commonInputHash"] == common_hash(project)
    final_project = copy.deepcopy(project)
    final_project["scene"]["stations"] = result["stations"]
    assert result["result"]["inputHash"] == input_hash(final_project)
    assert actual["coverage"] == pytest.approx(result["stats"]["coverageRatio"])
    assert actual["sinrP10"] == pytest.approx(result["stats"]["sinrP10Db"], abs=1e-9)
    assert not _independent_better(reference, actual)
    baseline_entry = _scalar_candidate_entry(project, candidate_map, (("site-0", 0.0),))
    assert not _independent_better(baseline_entry, actual)
    assert actual_placements == tuple((station["id"], station["txPowerDbm"]) for station in result["stations"])
    assert len({station["id"] for station in result["stations"]}) == len(result["stations"]) <= 2
    for station in result["stations"]:
        candidate = candidate_map[station["id"]]
        assert station["txPowerDbm"] in candidate["allowedPowerDbm"]
        assert (station["x"], station["y"], station["z"]) == (candidate["x"], candidate["y"], candidate["z"])
        assert station["antenna"] == _antenna()
    assert result["bestSoFarTrace"]
    trace = result["bestSoFarTrace"]
    trace_values = [{"coverage": item["coverageRatio"], "sinrP10": item["sinrP10Db"],
                     "powerMw": item["totalPowerMw"], "cost": item["cost"],
                     "ids": tuple(item["stationIds"])} for item in trace]
    for earlier, later in zip(trace_values, trace_values[1:]):
        # Trace omits per-ID power levels; compare all exposed fields and IDs.
        assert not _independent_better(earlier | {"powers": ()}, later | {"powers": ()})
    # A heuristic is allowed to stop short of exhaustive optimum, but report the measured gap.
    assert actual["coverage"] <= reference["coverage"] + 1e-12


def test_empty_candidates_fully_masked_domain_and_json_serialization_are_explicit():
    empty = _base_project(width=2.0, height=1.0, stations=[], candidates=[])
    no_candidate = optimize(empty, {"maxStations": 2, "maxEvaluations": 10,
                                    "timeLimitSeconds": 2.0, "coverageTarget": 0.95})
    assert no_candidate["stopReason"] == "no-candidates"
    assert no_candidate["stations"] == []
    assert no_candidate["feasible"] is True and no_candidate["targetReached"] is False

    masked = copy.deepcopy(empty)
    masked["scene"]["buildings"] = [{"id": "b", "name": "mask", "x": 1.0, "y": 0.5,
                                      "baseZ": 0.0, "widthM": 2.0, "depthM": 1.0,
                                      "heightM": 10.0, "yawDeg": 0.0, "obstructionLossDb": 20.0}]
    masked["scene"]["candidates"] = [{"id": "site", "name": "site", "x": 0.25, "y": 0.5,
                                       "z": 20.0, "allowedPowerDbm": [0.0], "cost": 1.0}]
    masked["radioConfig"]["gridStepM"] = 1.0
    masked["radioConfig"]["receiverHeightM"] = 1.5
    no_valid = optimize(masked, {"maxStations": 1, "maxEvaluations": 20,
                                 "timeLimitSeconds": 2.0, "coverageTarget": 0.95})
    assert no_valid["stats"]["status"] == "no-valid-points"
    assert no_valid["stats"]["coverageRatio"] is None
    assert no_valid["targetReached"] is False and no_valid["targetGap"] is None
    json.dumps(no_valid, allow_nan=False)
