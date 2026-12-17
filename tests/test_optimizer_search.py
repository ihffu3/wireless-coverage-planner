"""Focused M5 tests for shared-budget seeded multi-start optimization."""

import copy
import pytest

from backend.engine import ComputationCancelled, simulate
from backend.optimizer import optimize


def antenna():
    return {"kind": "omni", "gainDbi": 2.0, "azimuthDeg": 0.0, "downtiltDeg": 0.0,
            "hpbwHDeg": 360.0, "hpbwVDeg": 180.0, "maxAttenuationDb": 30.0}


def project():
    candidates = [
        {"id": f"site-{letter}", "name": letter, "x": x, "y": 5.0, "z": 20.0,
         "allowedPowerDbm": [0.0], "cost": 1.0}
        for letter, x in zip("abcde", (25.0, 55.0, 85.0, 115.0, 145.0))
    ]
    return {
        "id": "m5-search-fixture", "name": "M5 search fixture", "schemaVersion": 1,
        "revision": 0, "createdAt": "2026-10-01T00:00:00Z", "updatedAt": "2026-10-01T00:00:00Z",
        "scene": {"widthM": 150.0, "heightM": 10.0, "buildings": [], "stations": [],
                  "candidates": candidates},
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
                         "receiverGainDbi": 0.0, "gridStepM": 50.0, "receiverHeightM": 1.5,
                         "rxThresholdDbm": -70.0, "sinrThresholdDb": -100.0,
                         "model": "log-distance", "pathLossExponent": 2.0,
                         "referenceDistanceM": 1.0},
    }


def settings(**overrides):
    result = {"maxStations": 2, "maxEvaluations": 100, "timeLimitSeconds": 10.0,
              "coverageTarget": 1.0, "tolerance": 1e-9}
    result.update(overrides)
    return result


class LandscapeContext:
    """Controlled scoring landscape; materialization still uses the real simulator."""

    def __init__(self, values, clock=None):
        self.values = values
        self.clock = clock
        self.scored = []

    def score(self, placed_project, cancelled=None, progress=None):
        if cancelled and cancelled():
            raise ComputationCancelled("optimization cancelled")
        ids = frozenset(station["id"] for station in placed_project["scene"]["stations"])
        self.scored.append(ids)
        if self.clock:
            self.clock[0] += 0.02
        coverage = self.values.get(ids, 0.05)
        return {"coverageRatio": coverage, "sinrP10Db": 0.0, "totalPowerMw": float(len(ids)),
                "status": "ok", "coveredPoints": int(coverage * 100), "validPoints": 100}

    def materialize(self, placed_project, cancelled=None, progress=None):
        return simulate(placed_project, cancelled=cancelled)

    def diagnostics(self):
        return {"testLandscape": True}


def test_default_and_explicit_legacy_keep_core_result_and_add_deterministic_metadata():
    p = project()
    implicit = optimize(p, settings())
    explicit = optimize(p, settings(strategy="legacy", seed=0, startCount=4))

    assert {key: value for key, value in implicit.items() if key not in {
        "algorithmVersion", "strategy", "seed", "requestedStarts", "actualStarts", "budget"
    }} == {key: value for key, value in explicit.items() if key not in {
        "algorithmVersion", "strategy", "seed", "requestedStarts", "actualStarts", "budget"
    }}
    assert implicit["algorithmVersion"] == "legacy-v1"
    assert implicit["strategy"] == "legacy"
    assert implicit["seed"] == 0
    assert implicit["requestedStarts"] == implicit["actualStarts"] == 1
    assert implicit["budget"] == {"maxEvaluations": 100, "timeLimitSeconds": 10.0,
                                   "legacyEvaluations": implicit["evaluations"]}
    assert "evaluationDiagnostics" not in implicit


@pytest.mark.parametrize("settings_delta", [
    {"strategy": "unknown"}, {"seed": True}, {"seed": 1.0},
    {"startCount": True}, {"startCount": 0}, {"startCount": 17},
])
def test_search_request_settings_are_strict(settings_delta):
    with pytest.raises(ValueError):
        optimize(project(), settings(**settings_delta))


def test_multistart_can_remove_then_add_and_never_exceeds_one_shared_evaluation_budget():
    p = project()
    # Greedy legacy settles at {a}. A deterministic extra start begins at
    # {a,b,c}; it improves by removing a to get {b,c}, then adding d. This
    # controlled landscape makes the path interpretable and independent of RF.
    values = {
        frozenset(): 0.05,
        frozenset({"site-a"}): 0.90,
        frozenset({"site-b"}): 0.85,
        frozenset({"site-c"}): 0.84,
        frozenset({"site-d"}): 0.10,
        frozenset({"site-e"}): 0.10,
        frozenset({"site-a", "site-b"}): 0.50,
        frozenset({"site-a", "site-c"}): 0.40,
        frozenset({"site-a", "site-d"}): 0.30,
        frozenset({"site-a", "site-e"}): 0.30,
        frozenset({"site-a", "site-b", "site-c"}): 0.60,
        frozenset({"site-a", "site-b", "site-d"}): 0.60,
        frozenset({"site-a", "site-b", "site-e"}): 0.60,
        frozenset({"site-b", "site-c"}): 0.88,
        frozenset({"site-b", "site-c", "site-d"}): 0.94,
        frozenset({"site-b", "site-c", "site-e"}): 0.94,
        frozenset({"site-b", "site-c", "site-d", "site-e"}): 0.99,
    }
    first_context = LandscapeContext(values)
    first_progress = []
    first = optimize(p, settings(strategy="multistart", seed=0, startCount=3, maxStations=3),
                     context=first_context, progress=lambda pct, stage: first_progress.append(stage))
    second = optimize(p, settings(strategy="multistart", seed=0, startCount=3, maxStations=3),
                      context=LandscapeContext(values))

    assert tuple(sorted(station["id"] for station in first["stations"])) == ("site-b", "site-c", "site-d")
    assert first["stations"] == second["stations"]
    assert "multi-remove" in first_progress and "multi-add" in first_progress
    assert first["bestSoFarTrace"] == second["bestSoFarTrace"]
    assert first["evaluations"] <= 100
    assert first["budget"]["legacyEvaluations"] <= first["evaluations"]
    assert first["algorithmVersion"] == "multistart-v1.1"
    assert first["strategy"] == "multistart" and first["seed"] == 0
    assert first["requestedStarts"] == 3
    assert 1 <= first["actualStarts"] <= first["requestedStarts"]
    assert first["budget"]["maxEvaluations"] == 100
    assert first["budget"]["legacyEvaluations"] == second["budget"]["legacyEvaluations"]

    legacy_floor = optimize(p, settings(maxStations=3), context=LandscapeContext(values))
    shared_limit = legacy_floor["evaluations"] + 1
    limited = optimize(
        p, settings(strategy="multistart", seed=0, startCount=3, maxStations=3,
                    maxEvaluations=shared_limit), context=LandscapeContext(values)
    )
    assert limited["budget"]["legacyEvaluations"] == legacy_floor["evaluations"]
    assert limited["evaluations"] == shared_limit
    assert limited["stopReason"] == "evaluation-budget"
    assert limited["stats"]["coverageRatio"] >= legacy_floor["stats"]["coverageRatio"]


def test_multistart_with_one_evaluation_keeps_legacy_incumbent_and_reports_shortfall():
    result = optimize(project(), settings(strategy="multistart", seed=7, startCount=5, maxEvaluations=1))

    assert result["evaluations"] == 1
    assert result["budget"]["legacyEvaluations"] == 1
    assert result["actualStarts"] == 1
    assert result["requestedStarts"] == 5
    assert result["stations"] == []
    assert result["stopReason"] == "evaluation-budget"


def test_cached_config_checks_deadline_instead_of_running_search_past_time_limit(monkeypatch):
    p = project()
    clock = [0.0]
    values = {frozenset(): 0.05, frozenset({"site-a"}): 0.4,
              frozenset({"site-b"}): 0.3, frozenset({"site-c"}): 0.2,
              frozenset({"site-d"}): 0.1, frozenset({"site-e"}): 0.1}
    context = LandscapeContext(values, clock)
    monkeypatch.setattr("backend.optimizer.time.monotonic", lambda: clock[0])

    result = optimize(p, settings(maxStations=1, maxEvaluations=20, timeLimitSeconds=0.11), context=context)

    assert result["evaluations"] == 6
    assert result["stopReason"] == "time-limit"


def test_cancel_is_checked_before_returning_cached_configuration():
    p = project()
    values = {frozenset(): 0.05, frozenset({"site-a"}): 0.4,
              frozenset({"site-b"}): 0.3, frozenset({"site-c"}): 0.2,
              frozenset({"site-d"}): 0.1, frozenset({"site-e"}): 0.05}
    cancellation = {"enabled": False, "checks": 0}

    class NoScorePollingContext(LandscapeContext):
        def score(self, placed_project, cancelled=None, progress=None):
            return super().score(placed_project, None, progress)

    context = NoScorePollingContext(values)

    def cancelled():
        if not cancellation["enabled"]:
            return False
        cancellation["checks"] += 1
        return cancellation["checks"] >= 2

    def progress(_pct, stage):
        if stage == "greedy-add" and len(context.scored) == len(p["scene"]["candidates"]) + 1:
            cancellation["enabled"] = True

    with pytest.raises(ComputationCancelled):
        optimize(p, settings(maxStations=1), context=context, progress=progress, cancelled=cancelled)
    assert cancellation["checks"] == 2
    assert len(context.scored) == len(p["scene"]["candidates"]) + 1
    assert frozenset() in context.scored


def test_extra_starts_do_not_count_the_legacy_endpoint_again():
    p = project()
    p["scene"]["candidates"] = p["scene"]["candidates"][:1]
    result = optimize(p, settings(strategy="multistart", maxStations=1, startCount=4))
    assert result["requestedStarts"] == 4
    assert result["actualStarts"] == 1
