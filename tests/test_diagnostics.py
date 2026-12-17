"""M6 diagnosis classification and area-accounting tests."""

import copy
import math

import numpy as np

from backend.diagnostics import CLASS_NAMES, classify_coverage
from backend.evaluation import EvaluationContext
from backend.engine import input_hash, simulate


def test_four_failure_classes_are_exclusive_complete_and_threshold_inclusive():
    valid = np.array([True, True, True, True, False, False])
    rx = np.array([-85.0, -85.01, -84.99, -85.01, np.nan, np.nan])
    sinr = np.array([5.0, 5.0, 4.99, 4.99, np.nan, np.nan])
    areas = np.array([0.5, 0.5, 0.5, 0.5, 0.25, 0.25])

    classes, covered, blind_spots = classify_coverage(valid, rx, sinr, areas, True, -85.0, 5.0)

    assert CLASS_NAMES == ("covered", "rx-only-fail", "sinr-only-fail", "both-fail", "no-stations", "masked")
    assert classes.tolist() == ["covered", "rx-only-fail", "sinr-only-fail", "both-fail", "masked", "masked"]
    assert covered.tolist() == [True, False, False, False, False, False]
    assert blind_spots["analysisVersion"] == "analysis-v1.1"
    classes_summary = blind_spots["classes"]
    for name in CLASS_NAMES[:4]:
        assert classes_summary[name] == {"areaM2": 0.5, "pointCount": 1, "ratio": 0.25}
    assert classes_summary["no-stations"] == {"areaM2": 0.0, "pointCount": 0, "ratio": 0.0}
    assert classes_summary["masked"] == {"areaM2": 0.5, "pointCount": 2, "ratio": None}
    assert math.isclose(sum(classes_summary[name]["areaM2"] for name in CLASS_NAMES[:4]), 2.0)
    assert sum(classes_summary[name]["pointCount"] for name in CLASS_NAMES[:4]) == int(valid.sum())


def test_no_station_valid_cells_are_separate_from_masked_cells():
    valid = np.array([True, True, False])
    areas = np.array([0.8, 0.5, 0.2])
    classes, covered, blind_spots = classify_coverage(
        valid, np.full(3, np.nan), np.full(3, np.nan), areas, False, -90.0, 0.0
    )

    assert classes.tolist() == ["no-stations", "no-stations", "masked"]
    assert covered.tolist() == [False, False, False]
    summary = blind_spots["classes"]
    assert summary["no-stations"] == {"areaM2": 1.3, "pointCount": 2, "ratio": 1.0}
    assert all(summary[name] == {"areaM2": 0.0, "pointCount": 0, "ratio": 0.0}
               for name in CLASS_NAMES[:4])
    assert summary["masked"] == {"areaM2": 0.2, "pointCount": 1, "ratio": None}


def test_no_valid_cells_have_null_effective_ratios_and_mask_ratio_is_always_null():
    valid = np.array([False, False])
    areas = np.array([0.6, 0.4])
    classes, covered, blind_spots = classify_coverage(
        valid, np.array([np.nan, np.nan]), np.array([np.nan, np.nan]), areas, True, -90.0, 0.0
    )

    assert classes.tolist() == ["masked", "masked"]
    assert covered.tolist() == [False, False]
    summary = blind_spots["classes"]
    assert all(summary[name]["ratio"] is None for name in CLASS_NAMES[:5])
    assert summary["masked"] == {"areaM2": 1.0, "pointCount": 2, "ratio": None}


def test_evaluation_score_and_materialization_share_classes_without_changing_physics_hash():
    project = {
        "id": "m6-diagnostics", "name": "diagnostic fixture", "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-10-02T00:00:00Z", "updatedAt": "2026-10-02T00:00:00Z",
        "scene": {
            "widthM": 2.2, "heightM": 1.3,
            "buildings": [{"id": "b1", "name": "mask one center", "x": 0.5, "y": 0.5,
                           "baseZ": 0.0, "widthM": 1.0, "depthM": 1.0, "heightM": 20.0,
                           "yawDeg": 0.0, "obstructionLossDb": 10.0}],
            "stations": [{"id": "s1", "name": "station", "x": 2.0, "y": 0.5, "z": 8.0,
                           "enabled": True, "txPowerDbm": 18.0, "feederLossDb": 0.0,
                           "antenna": {"kind": "omni", "gainDbi": 2.0, "azimuthDeg": 0.0,
                                       "downtiltDeg": 0.0, "hpbwHDeg": 360.0, "hpbwVDeg": 180.0,
                                       "maxAttenuationDb": 30.0}}],
            "candidates": [],
        },
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
                        "receiverGainDbi": 0.0, "gridStepM": 1.0, "receiverHeightM": 1.5,
                        "rxThresholdDbm": -93.0, "sinrThresholdDb": 2.0, "model": "log-distance",
                        "pathLossExponent": 2.0, "referenceDistanceM": 1.0},
    }
    context = EvaluationContext()

    score = context.score(project)
    result = context.materialize(project)

    assert score == result["stats"]
    assert result["modelVersion"] == "engineering-v1"
    assert result["inputHash"] == input_hash(project)
    assert result["grid"] == {"columns": 3, "rows": 2, "stepM": 1.0, "receiverHeightM": 1.5}
    assert math.isclose(sum(point["areaM2"] for point in result["points"]), 2.86, abs_tol=1e-12)
    assert result["points"][0]["coverageClass"] == "masked"
    assert all("coverageClass" in point for point in result["points"])
    assert result["stats"]["blindSpots"]["analysisVersion"] == "analysis-v1.1"

    stats = result["stats"]
    classes = stats["blindSpots"]["classes"]
    valid_names = ("covered", "rx-only-fail", "sinr-only-fail", "both-fail")
    assert math.isclose(sum(classes[name]["areaM2"] for name in valid_names), stats["validAreaM2"], abs_tol=1e-12)
    assert sum(classes[name]["pointCount"] for name in valid_names) == stats["validPointCount"]
    assert classes["masked"]["ratio"] is None
    for point in result["points"]:
        if not point["valid"]:
            assert point["coverageClass"] == "masked"
            continue
        rx_passes = point["rxDbm"] >= project["radioConfig"]["rxThresholdDbm"]
        sinr_passes = point["sinrDb"] >= project["radioConfig"]["sinrThresholdDb"]
        expected = ("covered" if rx_passes and sinr_passes else
                    "rx-only-fail" if not rx_passes and sinr_passes else
                    "sinr-only-fail" if rx_passes and not sinr_passes else "both-fail")
        assert point["coverageClass"] == expected


def test_all_masked_materialized_grid_has_null_blindspot_ratios():
    project = {
        "id": "m6-all-masked", "name": "all masked", "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-10-02T00:00:00Z", "updatedAt": "2026-10-02T00:00:00Z",
        "scene": {"widthM": 1.0, "heightM": 1.0, "buildings": [
            {"id": "b1", "name": "full mask", "x": 0.5, "y": 0.5, "baseZ": 0.0,
             "widthM": 1.0, "depthM": 1.0, "heightM": 20.0, "yawDeg": 0.0,
             "obstructionLossDb": 10.0}], "stations": [], "candidates": []},
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
                        "receiverGainDbi": 0.0, "gridStepM": 1.0, "receiverHeightM": 1.5,
                        "rxThresholdDbm": -93.0, "sinrThresholdDb": 2.0, "model": "log-distance",
                        "pathLossExponent": 2.0, "referenceDistanceM": 1.0},
    }

    result = simulate(project)
    summary = result["stats"]["blindSpots"]["classes"]

    assert result["stats"]["status"] == "no-valid-points"
    assert result["stats"]["validAreaM2"] == 0.0
    assert all(summary[name]["ratio"] is None for name in CLASS_NAMES[:5])
    assert summary["masked"] == {"areaM2": 1.0, "pointCount": 1, "ratio": None}

    no_mask = copy.deepcopy(project)
    no_mask["id"] = "m6-no-stations"
    no_mask["scene"]["buildings"] = []
    no_station_result = simulate(no_mask)
    no_station = no_station_result["stats"]["blindSpots"]["classes"]
    assert no_station_result["stats"]["status"] == "no-stations"
    assert no_station_result["points"][0]["coverageClass"] == "no-stations"
    assert no_station["no-stations"] == {"areaM2": 1.0, "pointCount": 1, "ratio": 1.0}
    assert all(no_station[name] == {"areaM2": 0.0, "pointCount": 0, "ratio": 0.0}
               for name in CLASS_NAMES[:4])
    assert no_station["masked"] == {"areaM2": 0.0, "pointCount": 0, "ratio": None}
