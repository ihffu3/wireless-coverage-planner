"""Focused behavioral tests for cached engineering-v1 evaluation."""

import copy
import importlib.util
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.engine import ComputationCancelled, simulate
from backend.evaluation import EvaluationContext
from backend.optimizer import optimize


ROOT = Path(__file__).resolve().parents[1]
FROZEN_ENGINE = ROOT / "tests" / "fixtures" / "engine_v1.py"


def _station(station_id, x, power=18.0):
    return {
        "id": station_id, "name": station_id, "x": x, "y": 2.0, "z": 8.0,
        "enabled": True, "txPowerDbm": power, "feederLossDb": 1.25,
        "antenna": {"kind": "sector", "gainDbi": 7.0, "azimuthDeg": 135.0,
                    "downtiltDeg": 5.0, "hpbwHDeg": 75.0, "hpbwVDeg": 25.0,
                    "maxAttenuationDb": 30.0},
    }


def _project(width=12.0, height=8.0, step=1.0, stations=None):
    return {
        "id": "evaluation-test", "name": "evaluation fixture", "schemaVersion": 1,
        "revision": 0, "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z",
        "scene": {
            "widthM": width, "heightM": height,
            "buildings": [{"id": "b1", "name": "obstruction", "x": 6.0, "y": 4.0,
                           "baseZ": 0.0, "widthM": 2.0, "depthM": 2.0, "heightM": 12.0,
                           "yawDeg": 20.0, "obstructionLossDb": 14.0}],
            "stations": stations if stations is not None else [_station("s1", 1.0), _station("s2", 10.0, 15.0)],
            "candidates": [],
        },
        "radioConfig": {
            "frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
            "receiverGainDbi": 1.5, "gridStepM": step, "receiverHeightM": 1.5,
            "rxThresholdDbm": -93.0, "sinrThresholdDb": 2.0,
            "model": "log-distance", "pathLossExponent": 2.6, "referenceDistanceM": 1.0,
        },
    }


def _frozen_simulate(project):
    spec = importlib.util.spec_from_file_location("frozen_v1_engine_for_evaluation_test", FROZEN_ENGINE)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.simulate(copy.deepcopy(project))


def _compare_results(actual, expected):
    assert actual["modelVersion"] == expected["modelVersion"] == "engineering-v1"
    assert actual["inputHash"] == expected["inputHash"]
    assert actual["commonInputHash"] == expected["commonInputHash"]
    assert actual["grid"] == expected["grid"]
    for key, value in expected["stats"].items():
        other = actual["stats"][key]
        if isinstance(value, float):
            assert math.isclose(other, value, rel_tol=1e-10, abs_tol=1e-9), key
        else:
            assert other == value, key
    assert len(actual["points"]) == len(expected["points"])
    for point, baseline in zip(actual["points"], expected["points"]):
        for key in ("valid", "servingStationId", "covered"):
            assert point[key] == baseline[key], key
        for key in ("xM", "yM", "zM", "areaM2", "rxDbm", "sinrDb", "rateUpperBoundBps"):
            if point[key] is None or baseline[key] is None:
                assert point[key] is baseline[key]
            else:
                assert math.isclose(point[key], baseline[key], rel_tol=1e-10, abs_tol=1e-9), key


def test_stats_only_and_materialized_simulation_match_frozen_engine_exactly_where_discrete():
    source = _project()
    expected = _frozen_simulate(source)
    context = EvaluationContext()

    stats = context.score(source)
    actual = context.materialize(source)

    assert stats == actual["stats"]
    _compare_results(actual, expected)
    assert context.diagnostics()["materializations"] == 1


def test_geometry_and_tx_zero_response_cache_survive_names_power_and_threshold_changes():
    source = _project()
    context = EvaluationContext()
    first = context.score(source)
    renamed = copy.deepcopy(source)
    renamed["scene"]["buildings"][0]["name"] = "display-only"
    renamed["scene"]["stations"][0]["name"] = "display-only"
    renamed["scene"]["stations"][0]["txPowerDbm"] += 3.0
    renamed["radioConfig"]["rxThresholdDbm"] -= 1.0
    second = context.score(renamed)

    assert first != second
    diag = context.diagnostics()
    assert diag["perLayer"]["geometry"]["hits"] >= 1
    assert diag["perLayer"]["stationResponse"]["hits"] >= 2
    assert diag["hits"] >= 3


def test_physical_geometry_and_propagation_dependencies_miss_their_cache_layers():
    source = _project()
    context = EvaluationContext()
    context.score(source)
    renamed = copy.deepcopy(source)
    renamed["name"] = "new project name"
    renamed["scene"]["buildings"][0]["name"] = "new building name"
    context.score(renamed)
    before = context.diagnostics()

    changed_grid = copy.deepcopy(renamed)
    changed_grid["radioConfig"]["gridStepM"] = 0.5
    context.score(changed_grid)
    changed_path = copy.deepcopy(renamed)
    changed_path["scene"]["buildings"][0]["obstructionLossDb"] += 1.0
    context.score(changed_path)
    after = context.diagnostics()

    assert after["perLayer"]["geometry"]["misses"] > before["perLayer"]["geometry"]["misses"]
    assert after["perLayer"]["stationResponse"]["misses"] > before["perLayer"]["stationResponse"]["misses"]


def test_lru_current_and_peak_bytes_never_exceed_budget_and_evictions_are_counted():
    source = _project(width=10.0, height=10.0, step=1.0)
    context = EvaluationContext(cache_budget_bytes=5000)
    result = context.score(source)
    diagnostics = context.diagnostics()

    assert result["validPointCount"] > 0
    assert diagnostics["budgetBytes"] == 5000
    assert diagnostics["currentBytes"] <= 5000
    assert diagnostics["peakBytes"] <= 5000
    assert diagnostics["evictions"] > 0
    assert diagnostics["misses"] > 0


def test_zero_budget_disables_retention_but_preserves_score_and_reports_exact_zero_cache_bytes():
    source = _project()
    expected = EvaluationContext().score(source)
    context = EvaluationContext(cache_budget_bytes=0)

    assert context.score(source) == expected
    diagnostics = context.diagnostics()
    assert diagnostics["currentBytes"] == 0
    assert diagnostics["peakBytes"] == 0
    assert diagnostics["evictions"] == 0


def test_materialization_cancellation_is_checked_inside_large_output_loop(monkeypatch):
    source = _project(width=100.0, height=100.0, step=0.5, stations=[])
    import backend.engine as engine

    real_json_number = engine._json_number
    conversion_count = 0
    inside_materialization = False

    def observe_json_number(value):
        nonlocal conversion_count, inside_materialization
        conversion_count += 1
        # The no-station summary performs four finite-number conversions;
        # subsequent conversions are the first materialized receiver points.
        if conversion_count > 5:
            inside_materialization = True
        return real_json_number(value)

    monkeypatch.setattr(engine, "_json_number", observe_json_number)

    def cancel_after_materialization_starts():
        return inside_materialization

    with pytest.raises(ComputationCancelled):
        EvaluationContext().materialize(source, cancelled=cancel_after_materialization_starts)
    assert inside_materialization


def test_simulate_accepts_shared_context_and_optimizer_materializes_only_its_final_result():
    source = _project(width=5.0, height=4.0, step=1.0, stations=[])
    source["scene"]["buildings"] = []
    candidate = {"id": "c1", "name": "candidate", "x": 2.5, "y": 2.0, "z": 8.0,
                 "allowedPowerDbm": [18.0], "cost": 1.0}
    source["scene"]["candidates"] = [candidate]
    context = EvaluationContext()
    direct = simulate(source, context=context)
    expected = EvaluationContext().materialize(source)
    _compare_results(direct, expected)

    optimizer_context = EvaluationContext()
    optimized = optimize(source, {"maxStations": 1, "maxEvaluations": 1,
                                  "timeLimitSeconds": 20.0, "coverageTarget": 1.0},
                         context=optimizer_context)

    assert optimized["result"] is not None
    assert context.diagnostics()["materializations"] == 1
    assert optimized["evaluationDiagnostics"]["materializations"] == 1
    assert optimized["evaluationDiagnostics"]["timingSeconds"]["materialization"] >= 0.0


@pytest.mark.parametrize("explicit_context", [False, True])
def test_final_materialization_overrun_is_reported_after_search_without_changing_search_counts(
        monkeypatch, explicit_context):
    import backend.optimizer as optimizer_module

    clock = [0.0]
    monkeypatch.setattr(optimizer_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    real_materialize = EvaluationContext.materialize

    def materialize_then_cross_deadline(context, project, cancelled=None, progress=None):
        result = real_materialize(context, project, cancelled=cancelled, progress=progress)
        clock[0] = 2.0
        return result

    monkeypatch.setattr(EvaluationContext, "materialize", materialize_then_cross_deadline)
    source = _project(width=5.0, height=4.0, step=1.0, stations=[])
    source["scene"]["buildings"] = []
    settings = {"maxStations": 0, "maxEvaluations": 1, "timeLimitSeconds": 1.0,
                "coverageTarget": 1.0, "tolerance": 1e-9}
    supplied = EvaluationContext() if explicit_context else None

    result = optimize(source, settings, context=supplied)

    assert result["evaluations"] == 1
    assert result["stopReason"] == "time-limit"
    assert any("不是硬实时截止" in note for note in result["comparisonNotes"])
    if explicit_context:
        assert result["evaluationDiagnostics"]["minimumResultOverBudget"] is True
    else:
        assert "evaluationDiagnostics" not in result
