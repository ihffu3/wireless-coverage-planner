import base64
import csv
import io
import json
import copy

import pytest
from PIL import Image


@pytest.mark.parametrize("version, label", [("1.0.0", "V1.0"), ("1.1.0", "V1.1")])
@pytest.mark.parametrize("format", ["png", "html"])
def test_report_title_uses_immutable_experiment_version(export_data, version, label, format):
    from backend.exports import export_experiment
    _, result, experiment = copy.deepcopy(export_data)
    experiment["softwareVersion"] = version
    response = export_experiment(experiment, result, format)
    title = (Image.open(io.BytesIO(response.body)).info["Title"] if format == "png"
             else response.body.decode("utf-8"))
    assert f"三维无线网络覆盖仿真与基站部署优化软件 {label}" in title
    assert version in (Image.open(io.BytesIO(response.body)).info["SoftwareVersion"]
                       if format == "png" else title)


@pytest.fixture(scope="module")
def export_data():
    from backend.engine import simulate

    project = {
        "id": "export-test", "name": '<script>alert("x")</script> & campus',
        "schemaVersion": 1, "revision": 0,
        "createdAt": "2026-10-01T00:00:00Z", "updatedAt": "2026-10-01T00:00:00Z",
        "scene": {
            "widthM": 10, "heightM": 10,
            "buildings": [{"id": "b1", "name": "<img src=x onerror=alert(1)>",
                           "x": 5, "y": 5, "baseZ": 0, "widthM": 4, "depthM": 4,
                           "heightM": 10, "yawDeg": 0, "obstructionLossDb": 10}],
            "stations": [{"id": "s1", "name": "Site <one>", "x": 1, "y": 1, "z": 20,
                          "enabled": True, "txPowerDbm": 20, "feederLossDb": 0,
                          "antenna": {"kind": "omni", "gainDbi": 2, "azimuthDeg": 0,
                                      "downtiltDeg": 0, "hpbwHDeg": 360,
                                      "hpbwVDeg": 180, "maxAttenuationDb": 30}}],
            "candidates": [],
        },
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6,
                        "noiseFigureDb": 7, "receiverGainDbi": 0, "gridStepM": 2,
                        "receiverHeightM": 1.5, "rxThresholdDbm": -95,
                        "sinrThresholdDb": 5, "model": "log-distance",
                        "pathLossExponent": 2.7, "referenceDistanceM": 1},
    }
    result = simulate(project)
    # Preserve the historical optional-field-absent export contract explicitly.
    result["stats"].pop("blindSpots", None)
    for point in result["points"]:
        point.pop("coverageClass", None)
    experiment = {
        "id": "exp-export-1", "kind": "simulation", "inputHash": result["inputHash"],
        "commonInputHash": result["commonInputHash"], "projectId": project["id"],
        "inputSnapshot": project, "seed": 0, "softwareVersion": "1.0.0",
        "modelVersion": "engineering-v1", "createdAt": "2026-10-01T01:00:00Z",
        "status": "succeeded", "summary": result["stats"],
    }
    return project, result, experiment


def test_json_export_contains_experiment_snapshot_and_real_result(export_data):
    from backend.exports import export_experiment
    project, result, experiment = export_data
    response = export_experiment(experiment, result, "json")
    value = json.loads(response.body)
    assert value["experiment"] == experiment
    assert value["input"] == project
    assert value["result"] == result


def search_export_fixture(export_data, with_metadata=True):
    """Synthetic export-only record; numerical search quality is tested independently."""
    import copy
    project, grid, experiment = copy.deepcopy(export_data)
    settings = {"baselineId": "baseline-search", "maxStations": 2, "maxEvaluations": 40,
                "timeLimitSeconds": 10, "coverageTarget": .95, "tolerance": 1e-9}
    trace = {"evaluation": 1, "stage": "baseline", "coverageRatio": grid["stats"]["coverageRatio"],
             "sinrP10Db": grid["stats"]["sinrP10Db"], "totalPowerMw": grid["stats"]["totalPowerMw"],
             "cost": 1, "stationIds": ["s1"]}
    result = {"baselineId": "baseline-search", "stats": grid["stats"], "baselineStats": grid["stats"],
              "stations": project["scene"]["stations"], "result": grid,
              "baselineFeasible": False, "fairComparison": False, "comparisonNotes": [],
              "feasible": True, "targetReached": False, "targetGap": .2, "improved": False,
              "stopReason": "evaluation-budget", "evaluations": 40, "bestSoFarTrace": [trace]}
    if with_metadata:
        result.update(algorithmVersion="multistart-v1.1", strategy="multistart", seed=-9,
                      requestedStarts=4, actualStarts=2,
                      budget={"maxEvaluations": 40, "timeLimitSeconds": 10, "legacyEvaluations": 32})
        settings.update(strategy="multistart", seed=-9, startCount=4)
    experiment.update(kind="optimization", baselineId="baseline-search", optimizationSettings=settings,
                      seed=-9 if with_metadata else 0)
    return experiment, result


@pytest.mark.parametrize("format", ["json", "csv", "html", "png"])
def test_search_metadata_and_actual_starts_are_preserved_in_four_exports(export_data, format):
    from backend.exports import export_experiment
    experiment, result = search_export_fixture(export_data)
    response = export_experiment(experiment, result, format)
    assert response.status_code == 200
    if format == "json":
        record = json.loads(response.body)["result"]
        assert record["algorithmVersion"] == "multistart-v1.1"
        assert record["actualStarts"] == 2 and record["requestedStarts"] == 4
        assert record["seed"] == -9 and record["stopReason"] == "evaluation-budget"
    elif format == "csv":
        row = next(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
        assert row["algorithm_version"] == "multistart-v1.1"
        assert row["seed"] == "-9" and row["actual_starts"] == "2" and row["requested_starts"] == "4"
        assert row["stop_reason"] == "evaluation-budget"
        assert row["legacy_evaluations"] == "32" and row["max_evaluations"] == "40"
    elif format == "html":
        report = response.body.decode("utf-8")
        assert "multistart-v1.1" in report and "搜索记录" in report
        assert "实际起点" in report and "请求起点" in report and "-9" in report
    else:
        image = Image.open(io.BytesIO(response.body))
        record = json.loads(image.info["SearchMetadata"])
        assert record["algorithmVersion"] == "multistart-v1.1"
        assert record["actualStarts"] == 2 and record["requestedStarts"] == 4
        assert record["seed"] == -9 and record["stopReason"] == "evaluation-budget"


def test_old_search_exports_do_not_invent_algorithm_metadata(export_data):
    from backend.exports import export_experiment, TRACE_COLUMNS
    experiment, result = search_export_fixture(export_data, with_metadata=False)
    csv_response = export_experiment(experiment, result, "csv")
    reader = csv.DictReader(io.StringIO(csv_response.body.decode("utf-8-sig")))
    assert tuple(reader.fieldnames) == TRACE_COLUMNS
    assert "SearchMetadata" not in Image.open(io.BytesIO(export_experiment(experiment, result, "png").body)).info
    assert "multistart-v1.1" not in export_experiment(experiment, result, "html").body.decode("utf-8")


@pytest.mark.parametrize("format", ["json", "csv", "html", "png"])
@pytest.mark.parametrize("changes", [
    {"budget": []}, {"seed": "unknown"}, {"seed": True}, {"strategy": "unknown"},
    {"actualStarts": 0}, {"actualStarts": 5}, {"requestedStarts": True},
    {"budget": {"maxEvaluations": 4, "timeLimitSeconds": 10, "legacyEvaluations": 5}},
    {"budget": {"maxEvaluations": 40, "timeLimitSeconds": -1, "legacyEvaluations": 32}},
])
def test_malformed_search_record_is_rejected_consistently_in_all_formats(export_data, changes, format):
    from backend.exports import export_experiment
    experiment, result = search_export_fixture(export_data)
    result.update(changes)
    response = export_experiment(experiment, result, format)
    assert response.status_code == 422


def test_grid_csv_columns_and_mask_values_are_blank(export_data):
    from backend.exports import export_experiment
    _, result, experiment = export_data
    response = export_experiment(experiment, result, "csv")
    rows = list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert list(rows[0]) == ["x_m", "y_m", "z_m", "valid", "serving_station_id",
                             "rx_dbm", "sinr_db", "rate_upper_bound_bps", "area_m2", "covered"]
    masked = next(row for row in rows if row["valid"] == "false")
    assert all(masked[key] != "" for key in ("x_m", "y_m", "z_m", "area_m2"))
    assert all(masked[key] == "" for key in ("serving_station_id", "rx_dbm", "sinr_db", "rate_upper_bound_bps"))
    assert masked["covered"] == "false"


def test_png_is_real_grid_image_with_fixed_range_and_nonuniform_pixels(export_data):
    from backend.exports import export_experiment, _color
    _, result, experiment = export_data
    response = export_experiment(experiment, result, "png")
    encoded_image = Image.open(io.BytesIO(response.body))
    assert "三维无线网络覆盖仿真与基站部署优化软件 V1.0" in encoded_image.info["Title"]
    offset_x, offset_y = (int(value) for value in encoded_image.info["GridOffset"].split(","))
    scale = int(encoded_image.info["GridScale"])
    image = encoded_image.convert("RGB")
    assert image.width >= result["grid"]["columns"] and image.height >= result["grid"]["rows"]
    assert len(image.getcolors(maxcolors=100000)) > 2
    valid_rx = [point["rxDbm"] for point in result["points"] if point["valid"] and point["rxDbm"] is not None]
    assert max(valid_rx) - min(valid_rx) > 5
    # The north-east sample is not covered by the station marker and must use
    # the real receive-power value in the fixed rx color scale.
    sample = result["points"][-1]
    col = offset_x + (result["grid"]["columns"] - 1) * scale + scale // 2
    row = offset_y + scale // 2
    assert image.getpixel((col, row)) == _color(sample["rxDbm"], "rx")
    masked_index = next(index for index, point in enumerate(result["points"]) if not point["valid"])
    masked_col = masked_index % result["grid"]["columns"]
    masked_south_row = masked_index // result["grid"]["columns"]
    masked_row = result["grid"]["rows"] - 1 - masked_south_row
    assert image.getpixel((offset_x + masked_col * scale + scale // 2,
                           offset_y + masked_row * scale + scale // 2)) == (156, 163, 175)
    legend_top = int(encoded_image.info["LegendTop"])
    assert image.height > legend_top + 47
    assert image.getpixel((offset_x + 5, legend_top + 40)) == (156, 163, 175)
    assert response.headers["content-type"] == "image/png"


def test_export_palette_uses_frozen_five_srgb_stops_for_all_metrics():
    from backend.exports import _color
    stops = ((68, 1, 84), (59, 82, 139), (33, 145, 140),
             (94, 201, 98), (253, 231, 37))
    ranges = {"rx": (-110, -40), "sinr": (-10, 30), "rate": (0, 200e6)}
    for metric, (low, high) in ranges.items():
        for index, expected in enumerate(stops):
            value = low + (high - low) * index / 4
            assert _color(value, metric) == expected
        assert _color(low - 100, metric) == stops[0]
        assert _color(high + 100, metric) == stops[-1]


def test_html_is_self_contained_escaped_and_has_real_report_values(export_data):
    from backend.exports import export_experiment
    project, result, experiment = export_data
    response = export_experiment(experiment, result, "html")
    html = response.body.decode("utf-8")
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html
    assert "<script>alert" not in html
    assert "data:image/png;base64," in html
    assert "#440154 0%" in html and "#3b528b 25%" in html and "#21918c 50%" in html
    assert "#5ec962 75%" in html and "#fde725 100%" in html
    assert "建筑掩膜" in html and "区域内无定义接收功率" in html
    assert ".mask{background:#9ca3af}" in html
    assert ".undefined{background:#e5e7eb}" in html
    assert "网格索引绘制" in html and "实际单元面积" in html
    assert "1.0.0" in html and "engineering-v1" in html
    assert result["inputHash"] in html
    assert str(result["stats"]["validPointCount"]) in html
    assert "http://" not in html and "https://" not in html
    # The embedded image must itself decode as a real PNG.
    encoded = html.split("data:image/png;base64,", 1)[1].split('"', 1)[0]
    Image.open(io.BytesIO(base64.b64decode(encoded))).verify()


def test_optimization_csv_and_html_include_trace_fairness_and_final_stations(export_data):
    from backend.exports import export_experiment
    from backend.engine import simulate
    import copy
    project, simulation, experiment = export_data
    trace = [
        {"evaluation": 1, "stage": "baseline", "coverageRatio": 0.42,
         "sinrP10Db": 2.0, "totalPowerMw": 100.0, "cost": 1.0, "stationIds": ["s1"]},
        {"evaluation": 2, "stage": "move", "coverageRatio": 0.7,
         "sinrP10Db": 8.5, "totalPowerMw": 125.9, "cost": 1.0, "stationIds": ["site-final"]},
    ]
    optimized_project = copy.deepcopy(project)
    optimized_project["scene"]["stations"][0].update(id="site-final", name="Final <site>", x=9, y=9)
    optimized_grid = simulate(optimized_project)
    optimized = {
        "baselineId": "baseline-1", "stations": [{**project["scene"]["stations"][0],
                                                       "id": "site-final", "name": "Final <site>",
                                                       "x": 9, "y": 9}],
        "stats": optimized_grid["stats"], "baselineStats": simulation["stats"],
        "baselineFeasible": True, "fairComparison": False,
        "comparisonNotes": ["人工基准功率不在候选档位"], "feasible": True,
        "targetReached": False, "targetGap": 0.2,
        "improved": True, "stopReason": "evaluation-budget", "evaluations": 2,
        "bestSoFarTrace": trace, "result": optimized_grid,
    }
    opt_experiment = {**experiment, "id": "exp-opt-1", "kind": "optimization",
                      "inputHash": optimized_grid["inputHash"],
                      "commonInputHash": optimized_grid["commonInputHash"],
                      "summary": optimized_grid["stats"],
                      "baselineId": "baseline-1", "optimizationSettings": {
                          "baselineId": "baseline-1", "maxStations": 1, "maxEvaluations": 2,
                          "timeLimitSeconds": 5, "coverageTarget": 0.9, "tolerance": 1e-9}}
    csv_response = export_experiment(opt_experiment, optimized, "csv")
    csv_rows = list(csv.DictReader(io.StringIO(csv_response.body.decode("utf-8-sig"))))
    assert [row["evaluation"] for row in csv_rows] == ["1", "2"]
    assert csv_rows[1]["station_ids"] == "site-final"
    html = export_experiment(opt_experiment, optimized, "html").body.decode("utf-8")
    assert "fairComparison" not in html  # Human-facing wording is rendered instead.
    assert "不可公平比较" in html
    assert "evaluation-budget" in html
    assert "site-final" in html
    assert "人工基准功率不在候选档位" in html
    assert "最终部署约束合法" in html
    assert "未达到覆盖目标" in html
    assert "目标覆盖差距" in html
    assert "三维无线网络覆盖仿真与基站部署优化软件 V1.0" in html
    assert "noiseFigureDb" in html and "pathLossExponent" in html
    assert "完整输入快照" in html
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html
    encoded = html.split("data:image/png;base64,", 1)[1].split('"', 1)[0]
    final_raw = Image.open(io.BytesIO(base64.b64decode(encoded)))
    offset_x, offset_y = (int(value) for value in final_raw.info["GridOffset"].split(","))
    scale = int(final_raw.info["GridScale"])
    final_map = final_raw.convert("RGB")
    assert final_map.getpixel((offset_x + 4 * scale + scale // 2,
                               offset_y + scale // 2)) == (220, 38, 96)  # final station at (9, 9)


def test_no_station_csv_keeps_zero_rate_and_blank_undefined_radio_metrics(export_data):
    from backend.engine import simulate
    from backend.exports import export_experiment
    import copy
    project, _, experiment = export_data
    project = copy.deepcopy(project)
    project["scene"]["stations"][0]["enabled"] = False
    result = simulate(project)
    experiment = {**experiment, "inputSnapshot": project, "inputHash": result["inputHash"],
                  "commonInputHash": result["commonInputHash"], "summary": result["stats"]}
    rows = list(csv.DictReader(io.StringIO(export_experiment(experiment, result, "csv").body.decode("utf-8-sig"))))
    valid = next(row for row in rows if row["valid"] == "true")
    assert valid["serving_station_id"] == ""
    assert valid["rx_dbm"] == valid["sinr_db"] == ""
    assert valid["rate_upper_bound_bps"] == "0"
    png = export_experiment(experiment, result, "png")
    encoded_image = Image.open(io.BytesIO(png.body))
    image = encoded_image.convert("RGB")
    columns = result["grid"]["columns"]
    rows_count = result["grid"]["rows"]
    offset_x, offset_y = (int(value) for value in encoded_image.info["GridOffset"].split(","))
    scale = int(encoded_image.info["GridScale"])
    undefined_index = next(index for index, point in enumerate(result["points"])
                           if point["valid"] and point["rxDbm"] is None)
    col, row_south = undefined_index % columns, undefined_index // columns
    row = rows_count - 1 - row_south
    assert image.getpixel((offset_x + col * scale + scale // 2,
                           offset_y + row * scale + scale // 2)) == (229, 231, 235)


def test_partial_edge_grid_station_uses_actual_metre_cell_index(export_data):
    from backend.engine import simulate
    from backend.exports import export_experiment
    import copy
    project, _, experiment = export_data
    project = copy.deepcopy(project)
    project["scene"].update(widthM=13, heightM=11, buildings=[])
    project["scene"]["stations"][0].update(x=9, y=5)
    project["radioConfig"]["gridStepM"] = 5
    result = simulate(project)
    experiment = {**experiment, "inputSnapshot": project, "inputHash": result["inputHash"],
                  "commonInputHash": result["commonInputHash"], "summary": result["stats"]}
    response = export_experiment(experiment, result, "png")
    image = Image.open(io.BytesIO(response.body))
    assert image.info["StationCells"] == "s1:1,1"  # floor(9/5), floor(5/5)


def test_missing_or_malformed_result_fails_explicitly(export_data):
    from backend.exports import export_experiment
    _, _, experiment = export_data
    response = export_experiment(experiment, {}, "json")
    assert response.status_code == 422
    assert "detail" in json.loads(response.body)


@pytest.fixture
def diagnostic_export_data(export_data):
    import copy
    from backend.engine import simulate
    project, _, experiment = copy.deepcopy(export_data)
    result = simulate(project)
    experiment.update(summary=result["stats"], inputHash=result["inputHash"], commonInputHash=result["commonInputHash"])
    return project, result, experiment


@pytest.mark.parametrize("format", ["json", "csv", "html", "png"])
def test_diagnostic_exports_preserve_real_labels_areas_and_map(diagnostic_export_data, format):
    from backend.exports import export_experiment
    _, result, experiment = diagnostic_export_data
    response = export_experiment(experiment, result, format)
    assert response.status_code == 200
    labels = [point["coverageClass"] for point in result["points"]]
    if format == "json":
        value = json.loads(response.body)["result"]
        assert value["stats"]["blindSpots"] == result["stats"]["blindSpots"]
        assert [point["coverageClass"] for point in value["points"]] == labels
    elif format == "csv":
        rows = list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
        assert [row["coverage_class"] for row in rows] == labels
    elif format == "html":
        report = response.body.decode("utf-8")
        assert "盲区诊断" in report and "有效面积" in report
        for name in result["stats"]["blindSpots"]["classes"]:
            assert f'data-coverage-class="{name}"' in report
    else:
        image = Image.open(io.BytesIO(response.body))
        assert json.loads(image.info["BlindSpotMetadata"]) == result["stats"]["blindSpots"]
        assert json.loads(image.info["CoverageClasses"]) == labels
        left, top = map(int, image.info["DiagnosticGridOffset"].split(","))
        scale = int(image.info["GridScale"])
        palette = json.loads(image.info["CoveragePalette"])
        cols, rows = result["grid"]["columns"], result["grid"]["rows"]
        for index, label in enumerate(labels):
            position = (left + (index % cols) * scale, top + (rows-1-index//cols)*scale)
            assert image.getpixel(position) == tuple(palette[label])


@pytest.mark.parametrize("format", ["json", "csv", "html", "png"])
@pytest.mark.parametrize("defect", ["missing-label", "unknown-label", "wrong-area", "wrong-classification"])
def test_malformed_diagnostics_fail_consistently_in_all_exports(diagnostic_export_data, format, defect):
    from backend.exports import export_experiment
    _, result, experiment = diagnostic_export_data
    if defect == "missing-label":
        result["points"][0].pop("coverageClass")
    elif defect == "unknown-label":
        result["points"][0]["coverageClass"] = "invented-cause"
    elif defect == "wrong-area":
        result["stats"]["blindSpots"]["classes"]["covered"]["areaM2"] += 1
    else:
        point = next(p for p in result["points"] if p["valid"])
        point["coverageClass"] = "both-fail" if point["covered"] else "covered"
    assert export_experiment(experiment, result, format).status_code == 422


def test_historical_exports_do_not_invent_diagnostics(export_data):
    from backend.exports import export_experiment, GRID_COLUMNS
    _, result, experiment = export_data
    csv_rows = csv.DictReader(io.StringIO(export_experiment(experiment, result, "csv").body.decode("utf-8-sig")))
    assert tuple(csv_rows.fieldnames) == GRID_COLUMNS
    image = Image.open(io.BytesIO(export_experiment(experiment, result, "png").body))
    assert "BlindSpotMetadata" not in image.info and "DiagnosticGridOffset" not in image.info
    assert "历史结果未提供盲区诊断" in export_experiment(experiment, result, "html").body.decode("utf-8")
