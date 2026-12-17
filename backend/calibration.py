"""Pure, preview-only calibration of the engineering-v1 log-distance exponent."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import random
from collections import defaultdict
from typing import Any

from pydantic import ValidationError

from backend.engine import input_hash
from backend.geometry import free_space_path_loss_db, point_inside_building, sector_gain_dbi, segment_crosses_building
from backend.models import Project


MEASUREMENT_FIELDS = (
    "stationId", "xM", "yM", "zM", "frequencyHz", "rxDbm", "measurementKind",
)
MEASUREMENT_KIND = "single-station-rx"
MAX_CSV_BYTES = 2 * 1024 * 1024
MAX_ROWS = 10_000
MIN_EXPONENT = 1.0
MAX_EXPONENT = 6.0


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    return result


def _normalize_row(row: Any, row_number: int) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise ValueError(f"measurement row {row_number} must be an object")
    keys = set(row)
    expected = set(MEASUREMENT_FIELDS)
    missing, extra = expected - keys, keys - expected
    if missing or extra:
        detail = []
        if missing:
            detail.append("missing " + ", ".join(sorted(missing)))
        if extra:
            detail.append("unknown " + ", ".join(sorted(str(key) for key in extra)))
        raise ValueError(f"measurement row {row_number} has invalid fields: {'; '.join(detail)}")
    station_id = row["stationId"]
    if not isinstance(station_id, str) or not station_id or station_id != station_id.strip():
        raise ValueError(f"measurement row {row_number} stationId must be a non-empty exact string")
    kind = row["measurementKind"]
    if kind != MEASUREMENT_KIND:
        raise ValueError(f"measurement row {row_number} measurementKind must be {MEASUREMENT_KIND}")
    return {
        "stationId": station_id,
        "xM": _finite_number(row["xM"], f"measurement row {row_number} xM"),
        "yM": _finite_number(row["yM"], f"measurement row {row_number} yM"),
        "zM": _finite_number(row["zM"], f"measurement row {row_number} zM"),
        "frequencyHz": _finite_number(row["frequencyHz"], f"measurement row {row_number} frequencyHz"),
        "rxDbm": _finite_number(row["rxDbm"], f"measurement row {row_number} rxDbm"),
        "measurementKind": MEASUREMENT_KIND,
    }


def parse_measurements_csv(data: bytes) -> list[dict[str, Any]]:
    """Parse the exact v1.1 CSV columns from UTF-8 (optional BOM) bytes."""
    if not isinstance(data, bytes):
        raise ValueError("CSV data must be bytes")
    if len(data) > MAX_CSV_BYTES:
        raise ValueError("CSV exceeds 2 MiB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV must be UTF-8") from exc
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        try:
            header = next(reader)
        except StopIteration as exc:
            raise ValueError("CSV header is required") from exc
        if (len(header) != len(MEASUREMENT_FIELDS) or len(set(header)) != len(header)
                or set(header) != set(MEASUREMENT_FIELDS)):
            raise ValueError("CSV header must contain each exact measurement field once")
        rows = []
        for line_number, values in enumerate(reader, start=2):
            if not values:
                continue
            if len(values) != len(header):
                raise ValueError(f"CSV row {line_number} must contain exactly {len(header)} fields")
            if len(rows) >= MAX_ROWS:
                raise ValueError("CSV may contain at most 10000 measurement rows")
            raw = dict(zip(header, values))
            parsed: dict[str, Any] = {"stationId": raw["stationId"], "measurementKind": raw["measurementKind"]}
            for field in ("xM", "yM", "zM", "frequencyHz", "rxDbm"):
                value = raw[field].strip()
                if not value:
                    raise ValueError(f"CSV row {line_number} {field} is required")
                try:
                    parsed[field] = float(value)
                except ValueError as exc:
                    raise ValueError(f"CSV row {line_number} {field} must be numeric") from exc
            rows.append(_normalize_row(parsed, line_number))
    except csv.Error as exc:
        raise ValueError(f"malformed CSV: {exc}") from exc
    if not rows:
        raise ValueError("CSV must contain at least one measurement row")
    return rows


def _project_dict(project: Any) -> dict[str, Any]:
    if hasattr(project, "model_dump"):
        raw = project.model_dump(mode="json")
    elif isinstance(project, dict):
        raw = copy.deepcopy(project)
    else:
        raise ValueError("project must be a v1 Project object")
    if not isinstance(raw, dict):
        raise ValueError("project must be a v1 Project object")
    try:
        # Preserve the public v1 calculation hash and enforce both engine and
        # strict Project validation before any measurement is evaluated.
        input_hash(raw)
        Project.model_validate(raw)
    except (ValidationError, TypeError, KeyError, OverflowError, ValueError) as exc:
        raise ValueError(f"invalid Project: {exc}") from exc
    return raw


def validate_measurements(project: dict[str, Any], measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate and normalize measurement JSON without accepting caller group IDs."""
    snapshot = _project_dict(project)
    if not isinstance(measurements, list) or not measurements:
        raise ValueError("measurements must contain at least one row")
    if len(measurements) > MAX_ROWS:
        raise ValueError("measurements may contain at most 10000 rows")
    radio = snapshot["radioConfig"]
    if radio["model"] != "log-distance":
        raise ValueError("calibration requires the log-distance model")
    stations = {station["id"]: station for station in snapshot["scene"]["stations"]}
    buildings = snapshot["scene"]["buildings"]
    width, height = float(snapshot["scene"]["widthM"]), float(snapshot["scene"]["heightM"])
    frequency = float(radio["frequencyHz"])
    seen_rows = set()
    normalized = []
    for index, value in enumerate(measurements):
        row = _normalize_row(value, index + 1)
        station = stations.get(row["stationId"])
        if station is None:
            raise ValueError(f"measurement row {index + 1} references an unknown station")
        if station["enabled"] is not True:
            raise ValueError(f"measurement row {index + 1} station must be enabled")
        if row["frequencyHz"] <= 0.0 or row["frequencyHz"] != frequency:
            raise ValueError(f"measurement row {index + 1} frequencyHz must match the project frequency")
        if not (0.0 <= row["xM"] <= width and 0.0 <= row["yM"] <= height):
            raise ValueError(f"measurement row {index + 1} xM/yM must be inside scene bounds")
        # Measurements are absolute heights in the same coordinate system as
        # Station.z and RadioConfig.receiverHeightM, both limited to 500 m.
        if not (0.0 <= row["zM"] <= 500.0):
            raise ValueError(f"measurement row {index + 1} zM must be within [0, 500] m")
        if any(point_inside_building(row["xM"], row["yM"], row["zM"], building) for building in buildings):
            raise ValueError(f"measurement row {index + 1} is inside building geometry")
        duplicate_key = tuple(row[field] for field in MEASUREMENT_FIELDS)
        if duplicate_key in seen_rows:
            raise ValueError(f"measurement row {index + 1} duplicates a complete measurement row")
        seen_rows.add(duplicate_key)
        normalized.append(row)
    return normalized


def _group_key(point: tuple[float, float, float]) -> str:
    return ",".join(format(0.0 if value == 0.0 else value, ".17g") for value in point)


def _receiver_terms(project: dict[str, Any], row: dict[str, Any], exponent: float,
                    station: dict[str, Any] | None = None) -> tuple[float, float]:
    radio = project["radioConfig"]
    if station is None:
        station = next(item for item in project["scene"]["stations"] if item["id"] == row["stationId"])
    dx, dy, dz = row["xM"] - float(station["x"]), row["yM"] - float(station["y"]), row["zM"] - float(station["z"])
    horizontal = math.hypot(dx, dy)
    distance = max(1.0, math.sqrt(horizontal * horizontal + dz * dz))
    d0 = float(radio["referenceDistanceM"])
    distance_log = math.log10(max(distance, d0) / d0)
    azimuth = math.degrees(math.atan2(dx, dy)) % 360.0
    elevation = math.degrees(math.atan2(dz, horizontal))
    antenna_gain = sector_gain_dbi(station["antenna"], azimuth, elevation)
    path_loss = free_space_path_loss_db(float(radio["frequencyHz"]), d0)
    path_loss += 10.0 * exponent * distance_log
    for building in project["scene"]["buildings"]:
        if segment_crosses_building((float(station["x"]), float(station["y"]), float(station["z"])),
                                    (row["xM"], row["yM"], row["zM"]), building):
            path_loss += float(building["obstructionLossDb"])
    rx_dbm = (float(station["txPowerDbm"]) + antenna_gain + float(radio["receiverGainDbi"])
              - float(station["feederLossDb"]) - path_loss)
    return rx_dbm, distance_log


def _metrics(indices: list[int], predictions: list[float], rows: list[dict[str, Any]], group_keys: list[str]) -> dict[str, Any]:
    if not indices:
        raise ValueError("calibration split cannot be empty")
    errors = [predictions[index] - rows[index]["rxDbm"] for index in indices]
    if any(not math.isfinite(error) for error in errors):
        raise ValueError("measurement residuals exceed finite numeric range")
    scale = max((abs(error) for error in errors), default=0.0)
    rmse = 0.0 if scale == 0.0 else scale * math.sqrt(
        math.fsum((error / scale) ** 2 for error in errors) / len(errors))
    return {
        "biasDb": math.fsum(error / len(errors) for error in errors),
        "maeDb": math.fsum(abs(error) / len(errors) for error in errors),
        "rmseDb": rmse,
        "rowCount": len(indices),
        "groupCount": len({group_keys[index] for index in indices}),
    }


def preview_calibration(project: dict[str, Any], measurements: list[dict[str, Any]], seed: int = 0,
                         validation_fraction: float = 0.25, *, synthetic: bool) -> dict[str, Any]:
    """Fit only n on training coordinate groups and score a fixed holdout."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if isinstance(validation_fraction, bool) or not isinstance(validation_fraction, (int, float)):
        raise ValueError("validationFraction must be a finite number in (0, 0.5]")
    fraction = float(validation_fraction)
    if not math.isfinite(fraction) or not 0.0 < fraction <= 0.5:
        raise ValueError("validationFraction must be in (0, 0.5]")
    if not isinstance(synthetic, bool):
        raise ValueError("synthetic must be an explicit boolean")
    snapshot = _project_dict(project)
    rows = validate_measurements(snapshot, measurements)
    if snapshot["radioConfig"]["model"] != "log-distance":
        raise ValueError("calibration requires the log-distance model")
    if len(rows) < 12:
        raise ValueError("calibration requires at least 12 measurement rows and coordinate groups")

    groups: dict[tuple[float, float, float], list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        groups[(row["xM"], row["yM"], row["zM"])].append(index)
    coordinate_groups = sorted(groups)
    if len(coordinate_groups) < 12:
        raise ValueError("calibration requires at least 12 unique coordinate groups")
    validation_count = max(4, math.ceil(len(coordinate_groups) * fraction))
    if len(coordinate_groups) - validation_count < 8:
        raise ValueError("validation split would leave fewer than 8 training groups")
    shuffled = list(coordinate_groups)
    random.Random(seed).shuffle(shuffled)
    validation_group_tuples = set(shuffled[:validation_count])
    training_group_tuples = set(shuffled[validation_count:])
    validation_indices = sorted(index for key in validation_group_tuples for index in groups[key])
    training_indices = sorted(index for key in training_group_tuples for index in groups[key])
    keys_by_index = [_group_key((row["xM"], row["yM"], row["zM"])) for row in rows]

    stations_by_id = {station["id"]: station for station in snapshot["scene"]["stations"]}
    design = []
    for key in sorted(training_group_tuples):
        group_indices = groups[key]
        row_weight = 1.0 / len(group_indices)
        for index in group_indices:
            row = rows[index]
            zero_exponent_rx, distance_log = _receiver_terms(snapshot, row, 0.0, stations_by_id[row["stationId"]])
            design.append((distance_log, zero_exponent_rx - row["rxDbm"], row_weight))
    unique_distances = {entry[0] for entry in design}
    distance_span = max(unique_distances) - min(unique_distances)
    design_sum_squares = sum(weight * distance_log * distance_log
                             for distance_log, _loss_delta, weight in design)
    if len(unique_distances) < 3 or distance_span < 0.1 or design_sum_squares <= 1e-8:
        raise ValueError("training distances are not identifiable (need 3 distinct values, span >= 0.1, and design sum > 1e-8)")
    numerator_terms = [weight * distance_log * loss_delta for distance_log, loss_delta, weight in design]
    if any(not math.isfinite(value) for value in numerator_terms):
        raise ValueError("training measurements are pathological and do not produce a finite fit")
    try:
        numerator = math.fsum(numerator_terms)
    except OverflowError as exc:
        raise ValueError("training measurements are pathological and do not produce a finite fit") from exc
    unconstrained = numerator / (10.0 * design_sum_squares)
    if not math.isfinite(unconstrained):
        raise ValueError("training measurements are pathological and do not produce a finite fit")
    fitted = min(MAX_EXPONENT, max(MIN_EXPONENT, unconstrained))
    boundary_hit = fitted in (MIN_EXPONENT, MAX_EXPONENT)

    original = float(snapshot["radioConfig"]["pathLossExponent"])
    before_predictions = [_receiver_terms(snapshot, row, original, stations_by_id[row["stationId"]])[0]
                          for row in rows]
    after_predictions = [_receiver_terms(snapshot, row, fitted, stations_by_id[row["stationId"]])[0]
                         for row in rows]
    metrics = {
        "training": {
            "before": _metrics(training_indices, before_predictions, rows, keys_by_index),
            "after": _metrics(training_indices, after_predictions, rows, keys_by_index),
        },
        "validation": {
            "before": _metrics(validation_indices, before_predictions, rows, keys_by_index),
            "after": _metrics(validation_indices, after_predictions, rows, keys_by_index),
        },
    }
    training_groups = sorted({_group_key(key) for key in training_group_tuples})
    validation_groups = sorted({_group_key(key) for key in validation_group_tuples})
    training_index_set = set(training_indices)
    predictions = [{
        "index": index,
        "groupKey": keys_by_index[index],
        "partition": "training" if index in training_index_set else "validation",
        "observedRxDbm": row["rxDbm"],
        "beforeRxDbm": before_predictions[index],
        "afterRxDbm": after_predictions[index],
    } for index, row in enumerate(rows)]
    canonical_measurements = json.dumps(rows, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":"), allow_nan=False).encode("utf-8")
    limitations = ["Field accuracy is unverified; no independent field-validation measurements were supplied."]
    if synthetic:
        limitations.append("Measurements are explicitly marked synthetic and are not evidence of field accuracy.")
    return {
        "analysisVersion": "analysis-v1.1",
        "inputHash": input_hash(snapshot),
        "measurementsHash": hashlib.sha256(canonical_measurements).hexdigest(),
        "projectSnapshot": copy.deepcopy(snapshot),
        "rawMeasurements": copy.deepcopy(rows),
        "synthetic": synthetic,
        "fieldValidation": "unverified",
        "fit": {
            "originalExponent": original,
            "fittedExponent": fitted,
            "boundaryHit": boundary_hit,
            "minimum": MIN_EXPONENT,
            "maximum": MAX_EXPONENT,
            "distanceLogSpan": distance_span,
            "distinctDistanceCount": len(unique_distances),
            "designSumSquares": design_sum_squares,
        },
        "split": {
            "seed": seed,
            "requestedValidationFraction": fraction,
            "actualValidationFraction": validation_count / len(coordinate_groups),
            "trainingIndices": training_indices,
            "validationIndices": validation_indices,
            "trainingGroupKeys": training_groups,
            "validationGroupKeys": validation_groups,
        },
        "sampleCounts": {
            "rows": len(rows),
            "groups": len(coordinate_groups),
            "trainingRows": len(training_indices),
            "validationRows": len(validation_indices),
            "trainingGroups": len(training_group_tuples),
            "validationGroups": len(validation_group_tuples),
        },
        "metrics": metrics,
        "predictions": predictions,
        "limitations": limitations,
    }
