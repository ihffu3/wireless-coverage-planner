"""Pure calibration validation and holdout tests for the frozen v1.1 contract."""

from __future__ import annotations

import copy
import math

import pytest

from backend.calibration import parse_measurements_csv, preview_calibration, validate_measurements
from backend.engine import input_hash


FIELD_NAMES = ("stationId", "xM", "yM", "zM", "frequencyHz", "rxDbm", "measurementKind")


def project(*, model="log-distance", antenna=None, buildings=None):
    return {
        "id": "cal-project", "name": "calibration fixture", "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z",
        "scene": {
            "widthM": 5000.0, "heightM": 5000.0,
            "buildings": copy.deepcopy(buildings or []),
            "stations": [{
                "id": "tx-a", "name": "station", "x": 2500.0, "y": 2500.0, "z": 30.0,
                "enabled": True, "txPowerDbm": 30.0, "feederLossDb": 2.0,
                "antenna": copy.deepcopy(antenna or {
                    "kind": "omni", "gainDbi": 4.0, "azimuthDeg": 0.0,
                    "downtiltDeg": 0.0, "hpbwHDeg": 60.0, "hpbwVDeg": 30.0,
                    "maxAttenuationDb": 30.0,
                }),
            }], "candidates": [],
        },
        "radioConfig": {
            "frequencyHz": 2.4e9, "bandwidthHz": 20e6, "noiseFigureDb": 7.0,
            "receiverGainDbi": 1.5, "gridStepM": 500.0, "receiverHeightM": 1.5,
            "rxThresholdDbm": -95.0, "sinrThresholdDb": 5.0, "model": model,
            "pathLossExponent": 2.4, "referenceDistanceM": 1.0,
        },
    }


def hand_rx(project_value, x, y, z, exponent):
    """Independent scalar log-distance calculation for the no-building fixture."""
    station = project_value["scene"]["stations"][0]
    radio = project_value["radioConfig"]
    dx, dy, dz = x - station["x"], y - station["y"], z - station["z"]
    distance = max(1.0, math.sqrt(dx * dx + dy * dy + dz * dz))
    d0 = radio["referenceDistanceM"]
    pl0 = 32.44 + 20 * math.log10(radio["frequencyHz"] / 1e6) + 20 * math.log10(d0 / 1000.0)
    path_loss = pl0 + 10 * exponent * math.log10(max(distance, d0) / d0)
    return (station["txPowerDbm"] + station["antenna"]["gainDbi"]
            + radio["receiverGainDbi"] - station["feederLossDb"] - path_loss)


def measurements(project_value, exponent=3.25, distances=None):
    distances = distances or [100, 130, 160, 200, 260, 340, 450, 600, 800, 1050, 1400, 1800]
    return [{
        "stationId": "tx-a", "xM": 2500.0 + distance, "yM": 2500.0, "zM": 2.0,
        "frequencyHz": 2.4e9,
        "rxDbm": hand_rx(project_value, 2500.0 + distance, 2500.0, 2.0, exponent),
        "measurementKind": "single-station-rx",
    } for distance in distances]


def test_utf8_bom_csv_accepts_exact_schema_and_rejects_header_only():
    row = "tx-a,10,20,2,2400000000,-80,single-station-rx"
    parsed = parse_measurements_csv(("\ufeff" + ",".join(FIELD_NAMES) + "\r\n" + row + "\r\n").encode())
    assert parsed == [{
        "stationId": "tx-a", "xM": 10.0, "yM": 20.0, "zM": 2.0,
        "frequencyHz": 2400000000.0, "rxDbm": -80.0,
        "measurementKind": "single-station-rx",
    }]
    with pytest.raises(ValueError, match="at least one"):
        parse_measurements_csv((",".join(FIELD_NAMES) + "\n").encode())


def test_independent_hand_generated_measurements_recover_exponent_and_holdout():
    source = project()
    original = copy.deepcopy(source)
    rows = measurements(source)
    result = preview_calibration(source, rows, seed=17, validation_fraction=0.25, synthetic=True)

    assert result["analysisVersion"] == "analysis-v1.1"
    assert result["fieldValidation"] == "unverified"
    assert result["synthetic"] is True
    assert result["inputHash"] == input_hash(source)
    assert result["projectSnapshot"] == original
    assert result["fit"]["originalExponent"] == 2.4
    assert result["fit"]["fittedExponent"] == pytest.approx(3.25, abs=1e-10)
    assert result["fit"]["boundaryHit"] is False
    assert result["fit"]["minimum"] == 1.0 and result["fit"]["maximum"] == 6.0
    assert result["sampleCounts"] == {
        "rows": 12, "groups": 12, "trainingRows": 8, "validationRows": 4,
        "trainingGroups": 8, "validationGroups": 4,
    }
    assert result["split"]["requestedValidationFraction"] == 0.25
    assert result["split"]["actualValidationFraction"] == pytest.approx(4 / 12)
    assert result["rawMeasurements"] == rows
    assert len(result["measurementsHash"]) == 64
    assert set(result["split"]["trainingGroupKeys"]).isdisjoint(result["split"]["validationGroupKeys"])
    assert result["metrics"]["validation"]["after"]["rmseDb"] < 1e-9
    assert result["metrics"]["training"]["after"]["rmseDb"] < 1e-9
    assert result["predictions"][0]["observedRxDbm"] == rows[0]["rxDbm"]
    assert all(row["partition"] in {"training", "validation"} for row in result["predictions"])


def test_validation_rows_cannot_change_fitted_exponent_or_training_metrics():
    source = project()
    rows = measurements(source)
    base = preview_calibration(source, rows, seed=17, synthetic=False)
    changed = copy.deepcopy(rows)
    heldout = set(base["split"]["validationIndices"])
    for index in heldout:
        changed[index]["rxDbm"] += 20.0
    after = preview_calibration(source, changed, seed=17, synthetic=False)

    assert after["split"] == base["split"]
    assert after["fit"]["fittedExponent"] == pytest.approx(base["fit"]["fittedExponent"], abs=0.0)
    assert after["metrics"]["training"] == base["metrics"]["training"]
    assert after["metrics"]["validation"]["after"]["rmseDb"] > 10.0
    assert after["fieldValidation"] == "unverified"
    repeated = preview_calibration(source, rows, seed=17, synthetic=False)
    assert repeated["fit"] == base["fit"]
    assert repeated["split"] == base["split"]


def test_reference_distance_floor_is_used_for_near_measurements():
    source = project()
    source["radioConfig"]["referenceDistanceM"] = 100.0
    rows = measurements(source, distances=[10, 30, 50, 70, 100, 130, 160, 200, 340, 600, 1000, 1800])
    result = preview_calibration(source, rows, seed=17, synthetic=True)
    predicted = result["predictions"][0]["beforeRxDbm"]
    station = source["scene"]["stations"][0]
    radio = source["radioConfig"]
    fixed = (station["txPowerDbm"] + station["antenna"]["gainDbi"] + radio["receiverGainDbi"]
             - station["feederLossDb"] - (32.44 + 20 * math.log10(radio["frequencyHz"] / 1e6)
                                            + 20 * math.log10(100.0 / 1000.0)))
    assert math.sqrt((rows[0]["xM"] - station["x"]) ** 2 + (rows[0]["zM"] - station["z"]) ** 2) < 100.0
    assert predicted == pytest.approx(fixed, abs=1e-10)


def test_repeated_rows_at_one_coordinate_share_split_and_have_equal_fit_weight():
    source = project()
    rows = measurements(source)
    first = preview_calibration(source, rows, seed=2, synthetic=True)
    target_index = first["split"]["trainingIndices"][0]
    target = rows[target_index]
    inflated = copy.deepcopy(rows)
    for offset in range(1, 21):
        for delta in (-0.01 * offset, 0.01 * offset):
            repeated = copy.deepcopy(target)
            repeated["rxDbm"] += delta
            inflated.append(repeated)
    second = preview_calibration(source, inflated, seed=2, synthetic=True)

    assert first["sampleCounts"]["groups"] == second["sampleCounts"]["groups"] == 12
    assert first["sampleCounts"]["rows"] == 12
    assert second["sampleCounts"]["rows"] == 52
    assert first["fit"]["fittedExponent"] == pytest.approx(second["fit"]["fittedExponent"], abs=1e-12)
    assert set(first["split"]["trainingIndices"]).isdisjoint(first["split"]["validationIndices"])


def test_group_split_keeps_same_location_rows_together_even_across_stations():
    source = project()
    second_station = copy.deepcopy(source["scene"]["stations"][0])
    second_station.update({"id": "tx-b", "x": 2480.0, "txPowerDbm": 27.0})
    source["scene"]["stations"].append(second_station)
    rows = measurements(source)
    extra = copy.deepcopy(rows[3])
    extra.update({"stationId": "tx-b", "rxDbm": extra["rxDbm"] - 3.0})
    rows.append(extra)
    result = preview_calibration(source, rows, seed=0, synthetic=True)
    same_coordinate = [row for row in result["predictions"] if row["index"] in {3, 12}]

    assert len(same_coordinate) == 2
    assert same_coordinate[0]["groupKey"] == same_coordinate[1]["groupKey"]
    assert same_coordinate[0]["partition"] == same_coordinate[1]["partition"]


@pytest.mark.parametrize("changes", [
    {"stationId": "missing"}, {"frequencyHz": 5.8e9},
    {"measurementKind": "total-rssi"}, {"rxDbm": True}, {"xM": float("nan")},
    {"xM": -0.1}, {"yM": 5000.1}, {"zM": -0.1}, {"zM": 500.1},
    {"groupId": "fake"},
])
def test_measurement_rows_reject_unknown_units_services_and_nonfinite_values(changes):
    source = project()
    row = measurements(source)[0]
    row.update(changes)
    with pytest.raises(ValueError):
        validate_measurements(source, [row])


def test_disabled_station_and_free_space_projects_cannot_be_calibrated():
    source = project()
    source["scene"]["stations"][0]["enabled"] = False
    with pytest.raises(ValueError, match="enabled"):
        validate_measurements(source, measurements(source))
    free_space = project(model="free-space")
    with pytest.raises(ValueError, match="log-distance"):
        preview_calibration(free_space, measurements(free_space), synthetic=True)


def test_duplicate_full_rows_building_interior_and_bad_sample_counts_are_rejected():
    source = project()
    rows = measurements(source)
    with pytest.raises(ValueError, match="duplicate"):
        validate_measurements(source, rows + [copy.deepcopy(rows[0])])
    building = {"id": "b", "name": "building", "x": 2600.0, "y": 2500.0,
                "baseZ": 0.0, "widthM": 20.0, "depthM": 20.0, "heightM": 8.0,
                "yawDeg": 25.0, "obstructionLossDb": 15.0}
    with pytest.raises(ValueError, match="inside building"):
        validate_measurements(project(buildings=[building]), measurements(project(buildings=[building])))
    with pytest.raises(ValueError, match="12"):
        preview_calibration(source, rows[:11], synthetic=True)


def test_unidentifiable_training_geometry_and_insufficient_training_split_are_rejected():
    source = project()
    near = measurements(source, distances=[1.0 + i * 0.01 for i in range(12)])
    with pytest.raises(ValueError, match="identif|distance|span"):
        preview_calibration(source, near, synthetic=True)
    with pytest.raises(ValueError, match="training"):
        preview_calibration(source, measurements(source), validation_fraction=0.5, synthetic=True)
    with pytest.raises(ValueError, match="validationFraction"):
        preview_calibration(source, measurements(source), validation_fraction=0.0, synthetic=True)
    with pytest.raises(ValueError, match="seed"):
        preview_calibration(source, measurements(source), seed=True, synthetic=True)


def test_exponent_is_constrained_and_synthetic_flag_must_be_explicit_boolean():
    source = project()
    result = preview_calibration(source, measurements(source, exponent=8.0), synthetic=True)
    assert result["fit"]["fittedExponent"] == 6.0
    assert result["fit"]["boundaryHit"] is True
    with pytest.raises(ValueError, match="synthetic"):
        preview_calibration(source, measurements(source), synthetic=1)
    with pytest.raises(TypeError):
        preview_calibration(source, measurements(source))


def test_finite_but_pathological_rssi_and_unrepresentable_coordinates_are_rejected():
    source = project()
    extreme = measurements(source)
    for row in extreme:
        row["rxDbm"] = -1.7e308
    with pytest.raises(ValueError, match="pathological"):
        preview_calibration(source, extreme, synthetic=True)
    enormous = measurements(source)
    enormous[0]["xM"] = 10 ** 10000
    with pytest.raises(ValueError, match="finite"):
        validate_measurements(source, enormous)
    invalid_project = project()
    invalid_project["scene"]["widthM"] = 10 ** 10000
    with pytest.raises(ValueError, match="invalid Project"):
        validate_measurements(invalid_project, measurements(source))


def test_twelve_rows_with_coordinate_reuse_do_not_count_as_twelve_independent_groups():
    source = project()
    rows = measurements(source)
    repeated_locations = rows[:6] + [copy.deepcopy(row) for row in rows[:6]]
    for index, row in enumerate(repeated_locations[6:]):
        row["rxDbm"] += 0.25 + index * 0.01
    with pytest.raises(ValueError, match="12 unique coordinate"):
        preview_calibration(source, repeated_locations, synthetic=True)


def test_csv_rejects_extra_duplicate_or_malformed_headers_and_size_limits():
    rows = measurements(project())
    header = ",".join(FIELD_NAMES)
    line = ",".join(str(rows[0][field]) for field in FIELD_NAMES)
    with pytest.raises(ValueError, match="header"):
        parse_measurements_csv((header + ",groupId\n" + line + ",x\n").encode())
    with pytest.raises(ValueError, match="header"):
        parse_measurements_csv((header + ",xM\n" + line + ",1\n").encode())
    with pytest.raises(ValueError, match="2 MiB"):
        parse_measurements_csv(b" " * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="10000"):
        parse_measurements_csv((header + "\n" + (line + "\n") * 10001).encode())


def test_sector_and_building_prediction_matches_scalar_geometry_contract():
    sector = {"kind": "sector", "gainDbi": 12.0, "azimuthDeg": 90.0,
              "downtiltDeg": 5.0, "hpbwHDeg": 60.0, "hpbwVDeg": 30.0,
              "maxAttenuationDb": 25.0}
    building = {"id": "b", "name": "wall", "x": 2525.0, "y": 2500.0,
                "baseZ": 0.0, "widthM": 8.0, "depthM": 20.0, "heightM": 40.0,
                "yawDeg": 25.0, "obstructionLossDb": 18.0}
    source = project(antenna=sector, buildings=[building])
    rows = measurements(source)
    from backend.geometry import sector_gain_dbi, segment_crosses_building

    station = source["scene"]["stations"][0]
    for row in rows:
        dx, dy, dz = row["xM"] - station["x"], row["yM"] - station["y"], row["zM"] - station["z"]
        horizontal = math.hypot(dx, dy)
        distance = max(1.0, math.sqrt(horizontal * horizontal + dz * dz))
        gain = sector_gain_dbi(sector, math.degrees(math.atan2(dx, dy)) % 360.0,
                               math.degrees(math.atan2(dz, horizontal)))
        path_loss = 32.44 + 20 * math.log10(2400.0) + 20 * math.log10(1.0 / 1000.0)
        path_loss += 10.0 * 3.25 * math.log10(distance)
        if segment_crosses_building((station["x"], station["y"], station["z"]),
                                    (row["xM"], row["yM"], row["zM"]), building):
            path_loss += building["obstructionLossDb"]
        row["rxDbm"] = (station["txPowerDbm"] + gain + source["radioConfig"]["receiverGainDbi"]
                        - station["feederLossDb"] - path_loss)
    result = preview_calibration(source, rows, seed=17, synthetic=True)
    prediction = next(row for row in result["predictions"] if row["index"] == 0)
    assert result["fit"]["fittedExponent"] == pytest.approx(3.25, abs=1e-10)
    assert result["metrics"]["validation"]["after"]["rmseDb"] < 1e-9

    # The first sample lies on the 90-degree boresight but its ray crosses the box.
    point = rows[0]
    dx, dy, dz = point["xM"] - station["x"], point["yM"] - station["y"], point["zM"] - station["z"]
    horizontal = math.hypot(dx, dy)
    distance = max(1.0, math.sqrt(horizontal * horizontal + dz * dz))
    gain = sector_gain_dbi(sector, math.degrees(math.atan2(dx, dy)) % 360.0,
                           math.degrees(math.atan2(dz, horizontal)))
    d0 = source["radioConfig"]["referenceDistanceM"]
    pl0 = 32.44 + 20 * math.log10(2400.0) + 20 * math.log10(d0 / 1000.0)
    path_loss = pl0 + 10 * 2.4 * math.log10(max(distance, d0) / d0)
    assert segment_crosses_building((station["x"], station["y"], station["z"]),
                                    (point["xM"], point["yM"], point["zM"]), building)
    expected = station["txPowerDbm"] + gain + source["radioConfig"]["receiverGainDbi"]
    expected -= station["feederLossDb"] + path_loss + building["obstructionLossDb"]
    assert prediction["beforeRxDbm"] == pytest.approx(expected, abs=1e-10)
