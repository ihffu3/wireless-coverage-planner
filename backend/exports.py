"""Self-contained, deterministic experiment exports for the v1 API."""
from __future__ import annotations

import base64
import csv
import html
import io
import json
import math
import re
from typing import Any

from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from .diagnostics import CLASS_NAMES


class ExportDataError(ValueError):
    """Persisted metadata or results do not satisfy the export contract."""


GRID_COLUMNS = ("x_m", "y_m", "z_m", "valid", "serving_station_id", "rx_dbm",
                "sinr_db", "rate_upper_bound_bps", "area_m2", "covered")
TRACE_COLUMNS = ("evaluation", "stage", "coverage_ratio", "sinr_p10_db",
                 "total_power_mw", "cost", "station_ids")
SEARCH_CSV_COLUMNS = ("algorithm_version", "strategy", "seed", "requested_starts", "actual_starts",
                      "max_evaluations", "time_limit_seconds", "legacy_evaluations", "stop_reason")
MASK_RGB = (156, 163, 175)  # contracts/palette.json: #9ca3af
UNDEFINED_RGB = (229, 231, 235)  # contracts/palette.json: #e5e7eb
COVERAGE_PALETTE = {
    "covered": (22, 163, 74), "rx-only-fail": (37, 99, 235),
    "sinr-only-fail": (217, 119, 6), "both-fail": (220, 38, 38),
    "no-stations": (100, 116, 139), "masked": MASK_RGB,
}
COVERAGE_LABELS = dict(zip(CLASS_NAMES, ("覆盖", "接收功率未达标", "SINR未达标", "两项均未达标", "无启用站", "建筑掩膜")))
STAT_FIELDS = ("status", "coverageRatio", "validAreaM2", "coveredAreaM2", "validPointCount",
               "rxP10Dbm", "sinrP10Db", "rateP50Bps", "stationCount", "totalPowerMw")


def _finite_tree(value: Any, path: str = "result") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ExportDataError(f"{path} contains a non-finite number")
    if isinstance(value, dict):
        for key, child in value.items():
            _finite_tree(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _finite_tree(child, f"{path}[{index}]")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ExportDataError(message)


def _validate(experiment: dict, result: dict) -> tuple[dict, dict, dict]:
    _require(isinstance(experiment, dict), "experiment metadata must be an object")
    _require(isinstance(result, dict), "experiment result must be an object")
    _finite_tree(experiment, "experiment")
    _finite_tree(result)
    for key in ("id", "kind", "inputHash", "commonInputHash", "projectId", "inputSnapshot", "seed",
                "softwareVersion", "modelVersion", "createdAt", "status", "summary"):
        _require(key in experiment, f"experiment is missing {key}")
    _require(experiment["kind"] in {"simulation", "optimization"}, "unsupported experiment kind")
    _require(experiment["status"] == "succeeded", "only succeeded experiments can be exported")
    _validate_stats(experiment["summary"], "experiment.summary")
    project = experiment["inputSnapshot"]
    _require(isinstance(project, dict) and "scene" in project and "radioConfig" in project,
             "experiment input snapshot is incomplete")
    _require(isinstance(project["scene"], dict) and isinstance(project["radioConfig"], dict),
             "experiment input snapshot is malformed")
    for key in ("frequencyHz", "bandwidthHz", "receiverHeightM", "rxThresholdDbm", "sinrThresholdDb", "model"):
        _require(key in project["radioConfig"], f"input radioConfig is missing {key}")
    if experiment["kind"] == "optimization":
        _require("optimizationSettings" in experiment and "baselineId" in experiment,
                 "optimization metadata is missing baseline/settings")
        settings = experiment["optimizationSettings"]
        _require(isinstance(settings, dict), "optimizationSettings must be an object")
        for key in ("baselineId", "maxStations", "maxEvaluations", "timeLimitSeconds", "coverageTarget", "tolerance"):
            _require(key in settings, f"optimizationSettings is missing {key}")
        for key in ("stats", "baselineStats", "baselineFeasible", "fairComparison", "comparisonNotes",
                    "feasible", "targetReached", "targetGap", "improved", "stopReason", "evaluations",
                    "bestSoFarTrace", "result", "stations"):
            _require(key in result, f"optimization result is missing {key}")
        _search_metadata(result)  # Validate optional search records equally for every export format.
        _validate_stats(result["stats"], "optimization.stats")
        _validate_stats(result["baselineStats"], "optimization.baselineStats")
        _require(isinstance(result["baselineFeasible"], bool) and isinstance(result["fairComparison"], bool)
                 and isinstance(result["feasible"], bool) and isinstance(result["targetReached"], bool)
                 and isinstance(result["improved"], bool),
                 "optimization feasibility flags must be booleans")
        _require(result["targetGap"] is None or (isinstance(result["targetGap"], (int, float))
                                                 and not isinstance(result["targetGap"], bool)),
                 "targetGap must be a finite number or null")
        _require(isinstance(result["comparisonNotes"], list) and all(isinstance(item, str) for item in result["comparisonNotes"]),
                 "comparisonNotes must be strings")
        _require(isinstance(result["stations"], list), "optimization stations must be an array")
        for index, station in enumerate(result["stations"]):
            _require(isinstance(station, dict), f"optimization station {index} is malformed")
            for key in ("id", "x", "y", "z", "txPowerDbm"):
                _require(key in station, f"optimization station {index} is missing {key}")
        grid_result = result["result"]
        _require(isinstance(grid_result, dict), "optimization grid result is malformed")
    else:
        grid_result = result
    _require(isinstance(grid_result, dict), "grid result is malformed")
    for key in ("inputHash", "commonInputHash", "grid", "points", "stats"):
        _require(key in grid_result, f"grid result is missing {key}")
    _validate_stats(grid_result["stats"], "grid.stats")
    _require(experiment["summary"] == (result["stats"] if experiment["kind"] == "optimization" else grid_result["stats"]),
             "experiment summary does not match the stored result")
    _require(grid_result["inputHash"] == experiment["inputHash"],
             "experiment inputHash does not match its grid result")
    _require(grid_result["commonInputHash"] == experiment["commonInputHash"],
             "experiment commonInputHash does not match its grid result")
    grid = grid_result["grid"]
    _require(isinstance(grid, dict), "grid metadata is malformed")
    columns, rows = grid.get("columns"), grid.get("rows")
    _require(isinstance(columns, int) and isinstance(rows, int) and columns > 0 and rows > 0,
             "grid dimensions must be positive integers")
    points = grid_result["points"]
    _require(isinstance(points, list) and len(points) == columns * rows,
             "grid point count does not match dimensions")
    _require(isinstance(grid_result["stats"], dict), "grid statistics are malformed")
    for index, point in enumerate(points):
        _require(isinstance(point, dict), f"grid point {index} is malformed")
        for key in ("xM", "yM", "zM", "areaM2", "servingStationId", "rxDbm", "sinrDb", "rateUpperBoundBps"):
            _require(key in point, f"grid point {index} is missing {key}")
        for key in ("valid", "covered"):
            _require(isinstance(point.get(key), bool), f"grid point {index} has invalid {key}")
        if not point["valid"]:
            for key in ("rxDbm", "sinrDb", "rateUpperBoundBps", "servingStationId"):
                _require(point.get(key) is None, f"masked grid point {index} has a defined {key}")
    _validate_diagnostics(grid_result, project)
    if experiment["kind"] == "optimization":
        _require(result["stats"].get("blindSpots") == grid_result["stats"].get("blindSpots"), "optimization diagnostic summary differs from grid")
        _require(isinstance(result["bestSoFarTrace"], list), "optimization trace must be an array")
        for index, item in enumerate(result["bestSoFarTrace"]):
            _require(isinstance(item, dict), f"optimization trace item {index} is malformed")
            for key in ("evaluation", "stage", "coverageRatio", "sinrP10Db", "totalPowerMw", "cost", "stationIds"):
                _require(key in item, f"optimization trace item {index} is missing {key}")
            _require(isinstance(item["stationIds"], list), f"optimization trace item {index} stationIds must be an array")
    return project, grid_result, result



def _validate_diagnostics(grid_result: dict, project: dict) -> None:
    stats, points = grid_result["stats"], grid_result["points"]
    diagnostic = stats.get("blindSpots")
    if "blindSpots" not in stats:
        _require(not any("coverageClass" in p for p in points), "point classes lack diagnostic summary")
        return  # Historical results have no new fields and are never inferred.
    _require(isinstance(diagnostic, dict) and diagnostic.get("analysisVersion") == "analysis-v1.1",
             "invalid diagnostic analysis version")
    classes = diagnostic.get("classes")
    _require(isinstance(classes, dict) and set(classes) == set(CLASS_NAMES), "invalid diagnostic classes")
    grouped = {name: [] for name in CLASS_NAMES}
    radio = project["radioConfig"]
    for point in points:
        label = point.get("coverageClass")
        _require(label in grouped, "missing or unknown coverage class")
        if not point["valid"]:
            expected = "masked"
        elif stats["stationCount"] == 0:
            expected = "no-stations"
        else:
            _require(point["rxDbm"] is not None and point["sinrDb"] is not None, "defined station result lacks RX/SINR")
            rx_pass = point["rxDbm"] >= radio["rxThresholdDbm"]
            sinr_pass = point["sinrDb"] >= radio["sinrThresholdDb"]
            expected = "covered" if rx_pass and sinr_pass else "sinr-only-fail" if rx_pass else "rx-only-fail" if sinr_pass else "both-fail"
        _require(label == expected and point["covered"] == (label == "covered"), "coverage class differs from stored thresholds/coverage")
        area = point["areaM2"]
        _require(isinstance(area, (int, float)) and not isinstance(area, bool) and area >= 0, "invalid diagnostic cell area")
        grouped[label].append(area)
    valid_area = math.fsum(area for name in CLASS_NAMES[:-1] for area in grouped[name])
    def same_number(value, expected):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isclose(value, expected, rel_tol=1e-10, abs_tol=1e-8)
    _require(same_number(stats["validAreaM2"], valid_area), "diagnostic valid area does not close")
    _require(same_number(stats["coveredAreaM2"], math.fsum(grouped["covered"])), "diagnostic covered area differs")
    for name in CLASS_NAMES:
        entry = classes[name]
        _require(isinstance(entry, dict), "diagnostic class must be an object")
        area = math.fsum(grouped[name])
        _require(same_number(entry.get("areaM2"), area), "diagnostic class area differs from grid")
        count = entry.get("pointCount")
        _require(isinstance(count, int) and not isinstance(count, bool) and count == len(grouped[name]), "diagnostic class count differs from grid")
        ratio = entry.get("ratio")
        _require(ratio is None if name == "masked" or valid_area == 0 else same_number(ratio, area / valid_area), "diagnostic ratio has incorrect denominator")


def _validate_stats(stats: Any, path: str) -> None:
    _require(isinstance(stats, dict), f"{path} must be an object")
    for key in STAT_FIELDS:
        _require(key in stats, f"{path} is missing {key}")
    _require(stats["status"] in {"ok", "no-valid-points", "no-stations"}, f"{path}.status is invalid")


def _number(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExportDataError("CSV numeric field has an invalid value")
    if not math.isfinite(float(value)):
        raise ExportDataError("CSV numeric field is not finite")
    return format(value, ".12g")


def _csv_text(value: Any) -> str:
    text = str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _csv_grid(grid_result: dict) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    diagnostic = "blindSpots" in grid_result["stats"]
    writer.writerow(GRID_COLUMNS + (("coverage_class",) if diagnostic else ()))
    for point in grid_result["points"]:
        valid = point["valid"]
        writer.writerow([
            _number(point.get("xM")),
            _number(point.get("yM")),
            _number(point.get("zM")),
            str(valid).lower(),
            point.get("servingStationId") or "" if valid else "",
            _number(point.get("rxDbm")) if valid else "",
            _number(point.get("sinrDb")) if valid else "",
            _number(point.get("rateUpperBoundBps")) if valid else "",
            _number(point.get("areaM2")),
            str(bool(point["covered"])).lower(),
        ] + ([point["coverageClass"]] if diagnostic else []))
    return stream.getvalue().encode("utf-8-sig")


def _search_metadata(result: dict) -> dict:
    fields = ("algorithmVersion", "strategy", "seed", "requestedStarts", "actualStarts", "budget")
    metadata = {key: result[key] for key in fields if key in result}
    if metadata:
        if "algorithmVersion" in metadata:
            value = metadata["algorithmVersion"]
            _require(isinstance(value, str) and 0 < len(value) <= 120, "invalid search algorithm version")
        if "strategy" in metadata:
            _require(metadata["strategy"] in ("legacy", "multistart"), "invalid search strategy")
        if "seed" in metadata:
            _require(isinstance(metadata["seed"], int) and not isinstance(metadata["seed"], bool),
                     "search seed must be an integer")
        for key in ("requestedStarts", "actualStarts"):
            if key in metadata:
                _require(isinstance(metadata[key], int) and not isinstance(metadata[key], bool)
                         and 1 <= metadata[key] <= 16, f"invalid search {key}")
        if "actualStarts" in metadata and "requestedStarts" in metadata:
            _require(metadata["actualStarts"] <= metadata["requestedStarts"], "actual starts exceed requested starts")
        if "budget" in metadata:
            budget = metadata["budget"]
            _require(isinstance(budget, dict), "search budget must be an object")
            for key, lower in (("maxEvaluations", 1), ("legacyEvaluations", 0)):
                if key in budget:
                    _require(isinstance(budget[key], int) and not isinstance(budget[key], bool)
                             and lower <= budget[key] <= 100000, f"invalid search budget {key}")
            if "timeLimitSeconds" in budget:
                value = budget["timeLimitSeconds"]
                _require(isinstance(value, (int, float)) and not isinstance(value, bool)
                         and 0 < value <= 3600, "invalid search time budget")
            if "legacyEvaluations" in budget and "maxEvaluations" in budget:
                _require(budget["legacyEvaluations"] <= budget["maxEvaluations"], "legacy evaluations exceed shared budget")
            if "maxEvaluations" in budget:
                _require(result.get("evaluations", 0) <= budget["maxEvaluations"], "evaluations exceed shared budget")
        if "stopReason" in result:
            _require(isinstance(result["stopReason"], str) and bool(result["stopReason"]), "invalid search stop reason")
            metadata["stopReason"] = result["stopReason"]
    return metadata


def _csv_trace(result: dict) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    metadata = _search_metadata(result)
    writer.writerow(TRACE_COLUMNS + (SEARCH_CSV_COLUMNS if metadata else ()))
    budget = metadata.get("budget", {})
    search_values = ([_csv_text(metadata.get("algorithmVersion", "")), _csv_text(metadata.get("strategy", "")),
                      _number(metadata.get("seed")), _number(metadata.get("requestedStarts")),
                      _number(metadata.get("actualStarts")), _number(budget.get("maxEvaluations")),
                      _number(budget.get("timeLimitSeconds")), _number(budget.get("legacyEvaluations")),
                      _csv_text(metadata.get("stopReason", ""))] if metadata else [])
    for item in result["bestSoFarTrace"]:
        station_ids = item["stationIds"]
        _require(isinstance(station_ids, list), "trace stationIds must be an array")
        writer.writerow([_number(item["evaluation"]), _csv_text(item["stage"]),
                         _number(item["coverageRatio"]), _number(item["sinrP10Db"]),
                         _number(item["totalPowerMw"]), _number(item["cost"]),
                         ";".join(_csv_text(item_id) for item_id in station_ids)] + search_values)
    return stream.getvalue().encode("utf-8-sig")


def _color(value: float, metric: str) -> tuple[int, int, int]:
    ranges = {"rx": (-110.0, -40.0), "sinr": (-10.0, 30.0), "rate": (0.0, 200e6)}
    if metric not in ranges:
        raise ExportDataError("unsupported PNG metric")
    low, high = ranges[metric]
    fraction = min(1.0, max(0.0, (value - low) / (high - low)))
    stops = ((0x44, 0x01, 0x54), (0x3B, 0x52, 0x8B), (0x21, 0x91, 0x8C),
             (0x5E, 0xC9, 0x62), (0xFD, 0xE7, 0x25))
    scaled = fraction * (len(stops) - 1)
    index = min(len(stops) - 2, int(scaled))
    part = scaled - index
    return tuple(round(stops[index][channel] * (1 - part) + stops[index + 1][channel] * part)
                 for channel in range(3))


def _png(grid_result: dict, project: dict, experiment: dict, result: dict) -> bytes:
    grid = grid_result["grid"]
    columns, rows = grid["columns"], grid["rows"]
    image = Image.new("RGB", (columns, rows), MASK_RGB)
    pixels = image.load()
    kind = experiment["kind"]
    metric = "rx"
    stations = result.get("stations", []) if kind == "optimization" else project["scene"].get("stations", [])
    for index, point in enumerate(grid_result["points"]):
        column, row_from_south = index % columns, index // columns
        row = rows - 1 - row_from_south
        if not point["valid"]:
            pixels[column, row] = MASK_RGB
            continue
        value = point.get("rxDbm")
        if value is None:
            pixels[column, row] = UNDEFINED_RGB
        else:
            pixels[column, row] = _color(float(value), metric)
    scene = project["scene"]
    step = float(grid["stepM"])
    draw = ImageDraw.Draw(image)
    radius = max(1, min(columns, rows) // 60)
    station_cells = []
    for station in stations:
        if not station.get("enabled", True):
            continue
        col = min(columns - 1, max(0, math.floor(float(station["x"]) / step)))
        north_row = min(rows - 1, max(0, math.floor(float(station["y"]) / step)))
        station_cells.append(f"{station['id']}:{col},{north_row}")
        row = rows - 1 - north_row
        draw.ellipse((col - radius - 1, row - radius - 1, col + radius + 1, row + radius + 1),
                    fill=(255, 255, 255), outline=(24, 25, 28))
        draw.ellipse((col - radius, row - radius, col + radius, row + radius), fill=(220, 38, 96))
    scale = max(1, min(12, 640 // max(columns, rows)))
    if scale > 1:
        image = image.resize((columns * scale, rows * scale), Image.Resampling.NEAREST)
    official_name = "三维无线网络覆盖仿真与基站部署优化软件 V" + ".".join(experiment["softwareVersion"].split(".")[:2])
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
        small_font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
    except OSError:
        font = ImageFont.load_default()
        small_font = font
    title_box = draw.textbbox((0, 0), official_name, font=font)
    map_left = 24
    map_top = 54
    canvas_width = max(image.width + 48, title_box[2] + 48)
    subtitle = (f"{project.get('name','')} · RX −110…−40 dBm · {experiment['modelVersion']} · "
                "网格索引图，边缘统计按实际面积裁剪")
    subtitle_box = draw.textbbox((0, 0), subtitle, font=small_font)
    canvas_width = max(canvas_width, subtitle_box[2] + 48)
    legend_top = map_top + image.height + 22
    diagnostic = grid_result["stats"].get("blindSpots")
    diagnostic_top = legend_top + 94
    canvas_height = diagnostic_top + image.height + 110 if diagnostic else legend_top + 64
    if diagnostic:
        canvas_width = max(canvas_width, 760)
    canvas = Image.new("RGB", (canvas_width, canvas_height), "white")
    canvas_draw = ImageDraw.Draw(canvas)
    canvas_draw.text((24, 12), official_name, fill="#17212b", font=font)
    canvas_draw.text((24, 36), subtitle, fill="#52616d", font=small_font)
    canvas.paste(image, (map_left, map_top))
    legend_width = min(250, canvas_width - 48)
    for x in range(legend_width):
        color = _color(-110 + 70 * x / max(1, legend_width - 1), "rx")
        canvas_draw.line((map_left + x, legend_top, map_left + x, legend_top + 10), fill=color)
    canvas_draw.text((map_left, legend_top + 14), "−110 dBm", fill="#52616d", font=small_font)
    canvas_draw.text((map_left + legend_width - 65, legend_top + 14), "−40 dBm", fill="#52616d", font=small_font)
    canvas_draw.rectangle((map_left, legend_top + 35, map_left + 12, legend_top + 47), fill=MASK_RGB)
    canvas_draw.text((map_left + 18, legend_top + 32), "建筑掩膜", fill="#52616d", font=small_font)
    canvas_draw.rectangle((map_left + 110, legend_top + 35, map_left + 122, legend_top + 47), fill=UNDEFINED_RGB)
    canvas_draw.text((map_left + 128, legend_top + 32), "有效区域内无定义值", fill="#52616d", font=small_font)
    if diagnostic:
        class_image = Image.new("RGB", (columns, rows))
        class_pixels = class_image.load()
        for index, point in enumerate(grid_result["points"]):
            class_pixels[index % columns, rows - 1 - index // columns] = COVERAGE_PALETTE[point["coverageClass"]]
        if scale > 1:
            class_image = class_image.resize((columns * scale, rows * scale), Image.Resampling.NEAREST)
        canvas_draw.text((map_left, diagnostic_top - 24), "盲区诊断 · 使用原覆盖门限 · 类别不代表现场故障原因", fill="#17212b", font=small_font)
        canvas.paste(class_image, (map_left, diagnostic_top))
        for index, name in enumerate(CLASS_NAMES):
            x = map_left + (index % 3) * 240
            y = diagnostic_top + image.height + 14 + (index // 3) * 38
            entry = diagnostic["classes"][name]
            canvas_draw.rectangle((x, y, x + 12, y + 12), fill=COVERAGE_PALETTE[name])
            canvas_draw.text((x + 18, y - 2), COVERAGE_LABELS[name], fill="#52616d", font=small_font)
            ratio = "无有效分母" if entry["ratio"] is None else f'{entry["ratio"] * 100:.4g}%'
            canvas_draw.text((x + 18, y + 13), f'{entry["areaM2"]:.6g} m² · {ratio}', fill="#52616d", font=small_font)
    metadata = PngImagePlugin.PngInfo()
    if diagnostic:
        for key, value in (("BlindSpotMetadata", diagnostic), ("CoverageClasses", [p["coverageClass"] for p in grid_result["points"]]), ("CoveragePalette", COVERAGE_PALETTE)):
            metadata.add_text(key, json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True))
        metadata.add_text("DiagnosticGridOffset", f"{map_left},{diagnostic_top}")
    metadata.add_text("Title", official_name)
    metadata.add_text("SoftwareVersion", experiment["softwareVersion"])
    metadata.add_text("ModelVersion", experiment["modelVersion"])
    metadata.add_text("Description", f"{project.get('name','')} · {experiment['id']} · {experiment['inputHash']} · "
                      "Grid-index view; edge cell statistics use actual clipped cell area.")
    metadata.add_text("GridOffset", f"{map_left},{map_top}")
    metadata.add_text("GridScale", str(scale))
    metadata.add_text("LegendTop", str(legend_top))
    metadata.add_text("StationCells", ";".join(station_cells))
    if kind == "optimization" and (search := _search_metadata(result)):
        metadata.add_text("SearchMetadata", json.dumps(search, ensure_ascii=True, allow_nan=False, sort_keys=True))
    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True, pnginfo=metadata)
    return output.getvalue()


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _display(value: Any, unit: str = "") -> str:
    if value is None:
        return "无有效数据"
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ExportDataError("report value is not finite")
        text = f"{value:.6g}"
    else:
        text = str(value)
    return _esc(f"{text}{unit}")


def _stats_table(stats: dict, title: str) -> str:
    items = (
        ("状态", stats.get("status")),
        ("覆盖率", None if stats.get("coverageRatio") is None else f"{100 * stats['coverageRatio']:.4g}%"),
        ("有效面积", f"{stats.get('validAreaM2')} m²"),
        ("覆盖面积", f"{stats.get('coveredAreaM2')} m²"),
        ("有效点数", stats.get("validPointCount")),
        ("接收功率 P10", None if stats.get("rxP10Dbm") is None else f"{stats['rxP10Dbm']} dBm"),
        ("SINR P10", None if stats.get("sinrP10Db") is None else f"{stats['sinrP10Db']} dB"),
        ("理论速率上界 P50", None if stats.get("rateP50Bps") is None else f"{stats['rateP50Bps']} bit/s"),
        ("基站数", stats.get("stationCount")),
        ("总发射功率", None if stats.get("totalPowerMw") is None else f"{stats['totalPowerMw']} mW"),
    )
    rows = "".join(f"<tr><th>{_esc(label)}</th><td>{_display(value)}</td></tr>" for label, value in items)
    return f"<section><h2>{_esc(title)}</h2><table>{rows}</table></section>"


def _diagnostic_html(stats: dict) -> str:
    diagnostic = stats.get("blindSpots")
    if diagnostic is None:
        return "<section><h2>盲区诊断</h2><p>历史结果未提供盲区诊断。</p></section>"
    rows = []
    for name in CLASS_NAMES:
        item = diagnostic["classes"][name]
        ratio = "无有效分母" if item["ratio"] is None else f'{100 * item["ratio"]:.6g}%'
        rows.append(f'<tr data-coverage-class="{name}"><th>{COVERAGE_LABELS[name]}</th><td>{_display(item["areaM2"], " m²")}</td><td>{item["pointCount"]}</td><td>{ratio}</td></tr>')
    return ('<section><h2>盲区诊断</h2><p>沿用原覆盖门限；五类有效区域面积按有效面积为分母，建筑掩膜比例无有效分母。分类不代表现场故障原因。</p>'
            '<table><thead><tr><th>类别</th><th>面积</th><th>点数</th><th>占有效面积比例</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></section>')


def _optimization_html(result: dict, experiment: dict) -> str:
    settings = experiment["optimizationSettings"]
    notes = result["comparisonNotes"]
    _require(isinstance(notes, list), "comparisonNotes must be an array")
    note_html = "".join(f"<li>{_esc(note)}</li>" for note in notes)
    fairness = "可公平比较" if result["fairComparison"] else "不可公平比较"
    baseline_constraint = "合法" if result["baselineFeasible"] else "不合法"
    final_constraint = "合法" if result["feasible"] else "不合法"
    target_state = "已达到覆盖目标" if result["targetReached"] else "未达到覆盖目标"
    target_gap = _display(result["targetGap"])
    trace_rows = []
    trace = result["bestSoFarTrace"]
    for item in trace:
        trace_rows.append("<tr>" + "".join(f"<td>{_display(item[key])}</td>" for key in
                           ("evaluation", "stage", "coverageRatio", "sinrP10Db", "totalPowerMw", "cost")) +
                           f"<td>{_esc('; '.join(str(x) for x in item['stationIds']))}</td></tr>")
    trace_table = ("<table><thead><tr><th>评估</th><th>阶段</th><th>覆盖率</th><th>SINR P10 (dB)</th>"
                   "<th>总功率 (mW)</th><th>成本</th><th>站点 ID</th></tr></thead><tbody>" +
                   "".join(trace_rows) + "</tbody></table>")
    values = (("K 上限", settings.get("maxStations")), ("评估上限", settings.get("maxEvaluations")),
              ("时间上限", f"{settings.get('timeLimitSeconds')} s"),
              ("覆盖目标", settings.get("coverageTarget")), ("覆盖容差", settings.get("tolerance")))
    settings_table = "<table>" + "".join(f"<tr><th>{_esc(label)}</th><td>{_display(value)}</td></tr>" for label, value in values) + "</table>"
    search = _search_metadata(result)
    if search:
        search_fields = (("算法版本", "algorithmVersion"), ("策略", "strategy"), ("随机种子", "seed"),
                         ("请求起点", "requestedStarts"), ("实际起点", "actualStarts"))
        search_values = [(label, search.get(key, "历史结果未提供")) for label, key in search_fields]
        budget = search.get("budget", {})
        search_values += [(label, budget.get(key, "历史结果未提供")) for label, key in
                          (("共享评估上限", "maxEvaluations"), ("共享时间上限 (s)", "timeLimitSeconds"),
                           ("旧策略已用评估", "legacyEvaluations"))]
        search_table = "<table>" + "".join(f"<tr><th>{_esc(label)}</th><td>{_display(value)}</td></tr>"
                                         for label, value in search_values) + "</table>"
    else:
        search_table = "<p>历史结果未提供搜索记录。</p>"
    stations = result["stations"]
    # Cost comes from the real optimizer trace. Do not infer or label it as money.
    trace_cost = trace[-1].get("cost") if trace else None
    station_rows = "".join(
        f"<tr><td>{_esc(s.get('id',''))}</td><td>{_display(s.get('x'))}</td><td>{_display(s.get('y'))}</td>"
        f"<td>{_display(s.get('z'))}</td><td>{_display(s.get('txPowerDbm'))} dBm</td></tr>"
        for s in stations)
    station_table = ("<table><thead><tr><th>ID</th><th>x (m)</th><th>y (m)</th><th>z (m)</th><th>发射功率</th></tr></thead>"
                     f"<tbody>{station_rows}</tbody></table>")
    return (
        f"<section><h2>优化对比</h2><p>基准实验：{_esc(experiment['baselineId'])}；{_esc(fairness)}。"
        f"基准部署约束{_esc(baseline_constraint)}；最终部署约束{_esc(final_constraint)}；"
        f"覆盖目标状态：{_esc(target_state)}；目标覆盖差距：{target_gap}（覆盖率比例）。"
        f"有改进：{_display(result['improved'])}。</p><ul>{note_html}</ul>"
        f"{_stats_table(result['baselineStats'], '人工基准统计')}{_stats_table(result['stats'], '优化方案统计')}"
        f"<h3>优化约束</h3>{settings_table}<p>停止原因：{_esc(result['stopReason'])}；"
        f"评估次数：{_display(result['evaluations'])}；最终站点数：{_display(len(stations))}；"
        f"最终部署成本：{_display(trace_cost)}（无货币单位）。</p>"
        f"<h3>搜索记录</h3>{search_table}<h3>优化站点位置</h3>{station_table}"
        f"<h3>真实 best-so-far 轨迹</h3>{trace_table}</section>"
    )


def _html(experiment: dict, project: dict, grid_result: dict, result: dict, png: bytes) -> str:
    config = project["radioConfig"]
    stats = result["stats"]
    png64 = base64.b64encode(png).decode("ascii")
    project_name = _esc(project.get("name", "未命名项目"))
    official_name = "三维无线网络覆盖仿真与基站部署优化软件 V" + ".".join(experiment["softwareVersion"].split(".")[:2])
    title = f"{official_name} — {project_name}仿真报告"
    optimization = _optimization_html(result, experiment) if experiment["kind"] == "optimization" else ""
    notes = ("本报告使用合成示例和工程近似。建筑附加损耗按线段穿越累计，不模拟反射、绕射、真实材料穿透或现场校准。"
             "理论速率上界不等同于实际吞吐量。")
    params = (("输入哈希", experiment["inputHash"]), ("公共场景哈希", experiment["commonInputHash"]),
              ("实验 ID", experiment["id"]), ("生成时间", experiment["createdAt"]),
              ("seed", experiment["seed"]), ("softwareVersion", experiment["softwareVersion"]),
              ("modelVersion", experiment["modelVersion"]), ("频率", f"{config['frequencyHz']} Hz"),
              ("带宽", f"{config['bandwidthHz']} Hz"),
              ("噪声系数", f"{config['noiseFigureDb']} dB"),
              ("接收增益", f"{config['receiverGainDbi']} dBi"),
              ("网格步长", f"{config['gridStepM']} m"),
              ("接收高度", f"{config['receiverHeightM']} m"),
              ("覆盖门限", f"{config['rxThresholdDbm']} dBm / {config['sinrThresholdDb']} dB"),
              ("传播模型", config["model"]), ("路径损耗指数", config["pathLossExponent"]),
              ("参考距离", f"{config['referenceDistanceM']} m"),
              ("网格", f"{grid_result['grid']['columns']} × {grid_result['grid']['rows']}；{grid_result['grid']['stepM']} m"))
    param_rows = "".join(f"<tr><th>{_esc(key)}</th><td>{_display(value)}</td></tr>" for key, value in params)
    source = "合成示例" if str(project.get("id", "")).startswith("example-") else "用户项目输入快照"
    full_input = _esc(json.dumps(project, ensure_ascii=False, indent=2, allow_nan=False))
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f5f8;color:#17212b;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}}
main{{max-width:1080px;margin:32px auto;padding:0 20px}}header,.card,section{{background:#fff;border:1px solid #dce3e9;border-radius:12px;padding:22px;margin:0 0 18px}}
h1{{font-size:28px;margin:0 0 8px}}h2{{font-size:20px;margin:0 0 12px}}h3{{font-size:16px;margin:20px 0 8px}}.muted{{color:#52616d}}table{{width:100%;border-collapse:collapse;margin:8px 0 18px}}th,td{{padding:8px 10px;border-bottom:1px solid #e5eaee;text-align:left;vertical-align:top;overflow-wrap:anywhere}}th{{width:220px;color:#485763}}img{{display:block;width:100%;max-height:75vh;object-fit:contain;image-rendering:pixelated;margin:8px auto;border:1px solid #dce3e9}}.legend{{height:12px;border-radius:99px;background:linear-gradient(90deg,#440154 0%,#3b528b 25%,#21918c 50%,#5ec962 75%,#fde725 100%)}}.legend-label{{display:flex;justify-content:space-between;font-size:12px;color:#52616d}}.legend-masks{{display:flex;gap:18px;margin-top:8px;color:#52616d;font-size:12px}}.swatch{{display:inline-block;width:11px;height:11px;margin-right:5px;border:1px solid #bdc6cd;vertical-align:-1px}}.mask{{background:#9ca3af}}.undefined{{background:#e5e7eb}}details{{margin-top:14px}}pre{{max-height:60vh;overflow:auto;background:#f5f7f9;padding:14px;border-radius:6px;font:12px/1.5 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}}.print{{color:#52616d}}@media print{{body{{background:#fff}}main{{max-width:none;margin:0;padding:0}}header,.card,section{{break-inside:avoid;border-color:#bbb;box-shadow:none}}}}
</style></head><body><main>
<header><p class="muted">正式名称：{_esc(official_name)}</p><h1>{title}</h1>
<p>输入来源：{_esc(source)}；计算：工程近似（{_esc(experiment['modelVersion'])}）。</p><p class="print">可使用浏览器“打印”功能保存为纸质报告。</p></header>
<section><h2>实验与输入</h2><table>{param_rows}</table></section>
<section><details><summary>完整输入快照（JSON）</summary><pre>{full_input}</pre></details></section>
{_stats_table(stats, '仿真统计')}
{_diagnostic_html(grid_result['stats'])}
<section><h2>接收功率网格</h2><p>图像按网格索引绘制；边缘单元的覆盖和面积统计仍按边界裁剪后的实际单元面积计算。颜色范围固定为 −110 至 −40 dBm；灰色表示建筑掩膜，浅灰表示有效区域内无定义值。标记为当前结果站点。</p>
<div class="legend"></div><div class="legend-label"><span>−110 dBm</span><span>−40 dBm</span></div>
<div class="legend-masks"><span><i class="swatch mask"></i>建筑掩膜</span><span><i class="swatch undefined"></i>区域内无定义接收功率</span></div>
<img src="data:image/png;base64,{png64}" alt="接收功率网格及已提供的盲区诊断分类图"></section>
{optimization}
<section><h2>模型说明与限制</h2><p>{_esc(notes)}</p><p>软件版本 { _esc(experiment['softwareVersion']) }；模型版本 { _esc(experiment['modelVersion']) }。</p></section>
</main></body></html>'''


def export_experiment(experiment: dict, result: dict, format: str) -> Response:
    """Create one v1 export response; malformed persisted records fail explicitly."""
    try:
        _require(format in {"json", "csv", "html", "png"}, "unsupported export format")
        project, grid_result, full_result = _validate(experiment, result)
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "-", str(experiment["id"]))[:80] or "experiment"
        if format == "json":
            payload = {"experiment": experiment, "input": project, "result": result}
            return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="{safe_id}.json"'})
        if format == "csv":
            content = _csv_trace(result) if experiment["kind"] == "optimization" else _csv_grid(grid_result)
            return Response(content, media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{safe_id}.csv"'})
        png = _png(grid_result, project, experiment, full_result)
        if format == "png":
            return Response(png, media_type="image/png",
                            headers={"Content-Disposition": f'attachment; filename="{safe_id}.png"'})
        report = _html(experiment, project, grid_result, full_result, png)
        return HTMLResponse(report, headers={"Content-Disposition": f'attachment; filename="{safe_id}.html"'})
    except ExportDataError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return JSONResponse({"detail": f"实验导出数据无效：{str(exc) or exc.__class__.__name__}"}, status_code=422)
