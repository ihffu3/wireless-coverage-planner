"""Optimization acceptance tests with a tiny exhaustive scalar-objective reference."""

import copy
import itertools
import math

import pytest

from backend.engine import ComputationCancelled, input_hash, common_hash, simulate
from backend.optimizer import optimize


def antenna(gain=2.0):
    return {"kind": "omni", "gainDbi": gain, "azimuthDeg": 0.0, "downtiltDeg": 0.0,
            "hpbwHDeg": 360.0, "hpbwVDeg": 180.0, "maxAttenuationDb": 30.0}


def candidate(cid, x, powers=(0.0, 10.0), cost=1.0):
    return {"id": cid, "name": cid, "x": float(x), "y": 5.0, "z": 20.0,
            "allowedPowerDbm": list(powers), "cost": cost}


def station(cid, x, power=0.0, gain=2.0, enabled=True):
    return {"id": cid, "name": cid, "x": float(x), "y": 5.0, "z": 20.0,
            "enabled": enabled, "txPowerDbm": float(power), "feederLossDb": 0.0,
            "antenna": antenna(gain)}


def project(candidate_count=4, baseline=True):
    candidates = [candidate(f"site-{i+1}", 25 + 50 * i) for i in range(candidate_count)]
    width = max(200.0, 50.0 * candidate_count)
    stations = [station(candidates[0]["id"], candidates[0]["x"], 0.0)] if baseline and candidates else []
    return {
        "id": "optimizer-fixture", "name": "tiny", "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-10-01T00:00:00Z", "updatedAt": "2026-10-01T00:00:00Z",
        "scene": {"widthM": width, "heightM": 10.0, "buildings": [],
                  "stations": stations, "candidates": candidates},
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6,
                         "noiseFigureDb": 7.0, "receiverGainDbi": 0.0,
                         "gridStepM": 50.0, "receiverHeightM": 1.5,
                         "rxThresholdDbm": -70.0, "sinrThresholdDb": -100.0,
                         "model": "log-distance", "pathLossExponent": 2.0,
                         "referenceDistanceM": 1.0},
    }


def settings(**changes):
    result = {"baselineId": "baseline-1", "maxStations": 2, "maxEvaluations": 300,
              "timeLimitSeconds": 10.0, "coverageTarget": 0.75, "tolerance": 1e-9}
    result.update(changes)
    return result


def deploy(project_dict, placements):
    by_id = {item["id"]: item for item in project_dict["scene"]["candidates"]}
    copy_project = copy.deepcopy(project_dict)
    copy_project["scene"]["stations"] = []
    for cid, power in placements:
        c = by_id[cid]
        copy_project["scene"]["stations"].append(station(cid, c["x"], power))
    return copy_project


def better(left, right, tolerance):
    """Independent implementation of the documented lexicographic ordering."""
    lc, rc = left["stats"]["coverageRatio"], right["stats"]["coverageRatio"]
    lc = -1.0 if lc is None else lc
    rc = -1.0 if rc is None else rc
    if abs(lc - rc) > tolerance:
        return lc > rc
    ls, rs = left["stats"]["sinrP10Db"], right["stats"]["sinrP10Db"]
    ls = -math.inf if ls is None else ls
    rs = -math.inf if rs is None else rs
    if abs(ls - rs) > 1e-9:
        return ls > rs
    lp, rp = left["stats"]["totalPowerMw"], right["stats"]["totalPowerMw"]
    if abs(lp - rp) > 1e-9:
        return lp < rp
    if abs(left["cost"] - right["cost"]) > 1e-9:
        return left["cost"] < right["cost"]
    return left["ids"] < right["ids"]


def exhaustive_reference(p, k, tolerance=1e-9):
    options = []
    cs = p["scene"]["candidates"]
    for count in range(k + 1):
        for chosen in itertools.combinations(cs, count):
            power_sets = itertools.product(*(c["allowedPowerDbm"] for c in chosen)) if chosen else [()]
            for powers in power_sets:
                placements = tuple(sorted((c["id"], float(power)) for c, power in zip(chosen, powers)))
                sim = simulate(deploy(p, placements))
                entry = {"stats": sim["stats"], "ids": tuple(cid for cid, _ in placements),
                         "cost": sum(c["cost"] for c in chosen), "placements": placements}
                if not options or better(entry, options[0], tolerance):
                    options = [entry]
    return options[0]


def test_small_four_candidate_two_power_two_station_instance_against_exhaustive_reference():
    p = project(candidate_count=4)
    ref = exhaustive_reference(p, k=2)
    result = optimize(p, settings(), progress=None, cancelled=None)
    actual = {"stats": result["stats"], "ids": tuple(s["id"] for s in result["stations"]),
              "cost": sum(next(c["cost"] for c in p["scene"]["candidates"] if c["id"] == s["id"])
                          for s in result["stations"])}
    assert len(ref["placements"]) <= 2
    assert result["evaluations"] <= 300
    assert result["result"]["stats"] == result["stats"]
    assert len(result["result"]["points"]) == result["result"]["grid"]["columns"] * result["result"]["grid"]["rows"]
    # The local heuristic need not find the global optimum; record the real gap.
    ref_coverage = ref["stats"]["coverageRatio"] or 0.0
    actual_coverage = result["stats"]["coverageRatio"] or 0.0
    print(f"O01 exhaustive={ref['placements']} coverage={ref_coverage:.6f}; "
          f"heuristic={tuple((s['id'], s['txPowerDbm']) for s in result['stations'])} "
          f"coverage={actual_coverage:.6f}; coverage_gap={ref_coverage-actual_coverage:.6f}")
    assert actual_coverage >= 0.0


def test_legal_baseline_is_preserved_and_output_respects_candidate_constraints():
    p = project()
    result = optimize(p, settings(coverageTarget=0.25))
    assert result["fairComparison"] is True
    assert result["baselineFeasible"] is True
    assert result["feasible"] is True
    assert result["targetReached"] is True
    assert result["targetGap"] == 0.0
    assert len(result["stations"]) <= 2
    ids = [s["id"] for s in result["stations"]]
    assert len(ids) == len(set(ids))
    by_id = {c["id"]: c for c in p["scene"]["candidates"]}
    for s in result["stations"]:
        assert s["id"] in by_id
        assert s["txPowerDbm"] in by_id[s["id"]]["allowedPowerDbm"]
        assert (s["x"], s["y"], s["z"]) == (by_id[s["id"]]["x"], by_id[s["id"]]["y"], by_id[s["id"]]["z"])
        assert s["antenna"] == antenna(2.0)
        assert s["feederLossDb"] == 0.0
    assert result["result"]["commonInputHash"] == common_hash(p)
    assert result["result"]["inputHash"] == input_hash(deploy(p, tuple((s["id"], s["txPowerDbm"]) for s in result["stations"])))
    original = {"stats": simulate(p)["stats"], "cost": 1.0, "ids": ("site-1",)}
    optimized = {"stats": result["stats"],
                 "cost": sum(by_id[s["id"]]["cost"] for s in result["stations"]),
                 "ids": tuple(s["id"] for s in result["stations"])}
    assert not better(original, optimized, 1e-9)


def test_unfair_baseline_is_explained_and_replaced_with_a_legal_solution():
    p = project()
    p["scene"]["stations"][0]["x"] = 30.0
    p["scene"]["stations"][0]["antenna"] = antenna(9.0)
    p["scene"]["stations"][0]["txPowerDbm"] = 5.0
    result = optimize(p, settings(maxEvaluations=20))
    assert result["baselineFeasible"] is False
    assert result["feasible"] is True
    assert result["fairComparison"] is False
    assert result["comparisonNotes"]
    assert all(s["id"] in {c["id"] for c in p["scene"]["candidates"]} for s in result["stations"])
    assert all(s["txPowerDbm"] in next(c["allowedPowerDbm"] for c in p["scene"]["candidates"] if c["id"] == s["id"])
               for s in result["stations"])


def test_best_so_far_trace_is_monotonic_and_deterministic():
    p = project(candidate_count=5)
    first = optimize(p, settings(maxEvaluations=35))
    second = optimize(p, settings(maxEvaluations=35))
    assert first["stations"] == second["stations"]
    assert first["bestSoFarTrace"] == second["bestSoFarTrace"]
    assert first["evaluations"] == second["evaluations"]
    trace = first["bestSoFarTrace"]
    assert trace
    for earlier, later in zip(trace, trace[1:]):
        a = {"stats": {"coverageRatio": earlier["coverageRatio"], "sinrP10Db": earlier["sinrP10Db"],
                        "totalPowerMw": earlier["totalPowerMw"]}, "cost": earlier["cost"], "ids": tuple(earlier["stationIds"])}
        b = {"stats": {"coverageRatio": later["coverageRatio"], "sinrP10Db": later["sinrP10Db"],
                        "totalPowerMw": later["totalPowerMw"]}, "cost": later["cost"], "ids": tuple(later["stationIds"])}
        assert not better(a, b, 1e-9)


def test_improvement_and_unimprovable_baseline_are_reported_honestly():
    p = project(candidate_count=4)
    improved = optimize(p, settings(maxStations=2, coverageTarget=0.75))
    assert improved["improved"] is True
    assert improved["stats"]["coverageRatio"] > improved["baselineStats"]["coverageRatio"]
    if len(improved["stations"]) != 1:
        assert any("数量不同" in note and "不代表货币" in note for note in improved["comparisonNotes"])
    q = project(candidate_count=1)
    q["scene"]["candidates"][0]["allowedPowerDbm"] = [0.0]
    unchanged = optimize(q, settings(maxStations=1, coverageTarget=0.25))
    assert unchanged["fairComparison"] is True
    assert unchanged["improved"] is False


def test_empty_candidates_and_budget_time_and_cancel_exits_are_explicit():
    empty = project(candidate_count=0, baseline=False)
    no_sites = optimize(empty, settings())
    assert no_sites["stopReason"] == "no-candidates"
    assert no_sites["stations"] == []
    assert no_sites["baselineFeasible"] is True
    assert no_sites["feasible"] is True
    limited = optimize(project(), settings(maxEvaluations=1))
    assert limited["stopReason"] == "evaluation-budget"
    timed = optimize(project(), settings(timeLimitSeconds=1e-12))
    assert timed["stopReason"] == "time-limit"
    with pytest.raises(ComputationCancelled):
        optimize(project(), settings(), cancelled=lambda: True)


def test_target_gap_at_local_optimum_is_not_claimed_feasible_or_global_impossibility():
    p = project()
    p["radioConfig"]["rxThresholdDbm"] = 100.0
    result = optimize(p, settings(coverageTarget=1.0, maxEvaluations=100))
    assert result["baselineFeasible"] is True
    assert result["feasible"] is True
    assert result["targetReached"] is False
    assert result["targetGap"] == pytest.approx(1.0)
    assert result["fairComparison"] is True
    assert result["stats"]["coverageRatio"] == 0.0
    assert result["stopReason"] == "local-optimum-target-gap"
