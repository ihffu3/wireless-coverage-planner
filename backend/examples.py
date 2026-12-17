"""Deterministic synthetic v1 projects; inputs are not measured field data."""
from __future__ import annotations

import copy

from backend.models import Project

INDEX = [
    {"id": "campus", "name": "校园园区", "description": "400×300 m 合成校园，20 栋建筑、3 个基站、12 个候选点，网格 5 m。"},
    {"id": "office", "name": "办公园区", "description": "180×120 m 合成办公场景，12 栋建筑、3 个基站、12 个候选点。"},
    {"id": "industrial", "name": "工业园区", "description": "500×260 m 合成工业场景，10 栋建筑、3 个基站、12 个候选点。"},
]


def _make_project(key: str) -> dict:
    if key == "campus":
        width, height, n_buildings = 400, 300, 20
        bw, bd = 25, 18
    elif key == "office":
        width, height, n_buildings = 180, 120, 12
        bw, bd = 18, 15
    elif key == "industrial":
        width, height, n_buildings = 500, 260, 10
        bw, bd = 32, 24
    else:
        raise KeyError(key)

    # Building centers occupy a regular interior lattice. Sites are placed on
    # clear perimeter/service lanes, away from all building footprints.
    cols = 5 if n_buildings == 20 else (4 if n_buildings == 12 else 5)
    rows = (n_buildings + cols - 1) // cols
    buildings = []
    for i in range(n_buildings):
        col, row = i % cols, i // cols
        x = width * (col + 1) / (cols + 1)
        y = height * (row + 1) / (rows + 1)
        buildings.append({
            "id": f"building-{i + 1:02d}", "name": f"建筑 {i + 1:02d}",
            "x": round(x, 3), "y": round(y, 3), "baseZ": 0,
            "widthM": bw, "depthM": bd, "heightM": 12 + (i % 4) * 3,
            "yawDeg": [0, 15, 345, 90][i % 4], "obstructionLossDb": 12 + i % 8,
        })

    if key == "campus":
        site_y = [12, height - 12]
        site_x = [12, width * .2, width * .4, width * .6, width * .8, width - 12]
        sites = [(round(x, 3), round(y, 3), 20) for y in site_y for x in site_x]
    else:
        site_y = [10, height - 10]
        site_x = [10, width * .2, width * .4, width * .6, width * .8, width - 10]
        sites = [(round(x, 3), round(y, 3), 20) for y in site_y for x in site_x]

    candidates = [{
        "id": f"site-{i + 1:02d}", "name": f"候选点 {i + 1:02d}",
        "x": x, "y": y, "z": z, "allowedPowerDbm": [17, 20, 23], "cost": 1,
    } for i, (x, y, z) in enumerate(sites)]
    stations = [{
        "id": candidate["id"], "name": f"人工基站 {i + 1}",
        "x": candidate["x"], "y": candidate["y"], "z": candidate["z"],
        "enabled": True, "txPowerDbm": [17, 20, 23][i], "feederLossDb": 0,
        "antenna": {"kind": "omni", "gainDbi": 2, "azimuthDeg": 0,
                    "downtiltDeg": 0, "hpbwHDeg": 360, "hpbwVDeg": 180,
                    "maxAttenuationDb": 30},
    } for i, candidate in enumerate(candidates[:3])]
    current = "2026-10-01T00:00:00Z"
    return {
        "id": f"example-{key}", "name": INDEX[[x["id"] for x in INDEX].index(key)]["name"],
        "schemaVersion": 1, "revision": 0, "createdAt": current, "updatedAt": current,
        "scene": {"widthM": width, "heightM": height, "buildings": buildings,
                  "stations": stations, "candidates": candidates},
        "radioConfig": {"frequencyHz": 2.4e9, "bandwidthHz": 20e6,
                        "noiseFigureDb": 7, "receiverGainDbi": 0,
                        "gridStepM": 5 if key == "campus" else 2.5,
                        "receiverHeightM": 1.5, "rxThresholdDbm": -95,
                        "sinrThresholdDb": 5, "model": "log-distance",
                        "pathLossExponent": 2.7, "referenceDistanceM": 1},
    }


def list_examples() -> list[dict]:
    return copy.deepcopy(INDEX)


def get_example(key: str) -> dict:
    return Project.model_validate(_make_project(key)).model_dump(mode="json")
