"""Immutable grid/height comparisons of existing successful simulation inputs."""
from __future__ import annotations

import copy
import uuid
from backend import storage
from backend.engine import MODEL_VERSION, input_hash
from backend.models import AnalysisGroupRequest, now_iso

ANALYSIS_VERSION = "analysis-v1.1"


def _difference(after, before, factor=1.0):
    return None if after is None or before is None else factor * (after - before)


def create_group(request: AnalysisGroupRequest, *, software_version: str) -> dict:
    ids = request.experimentIds
    if len(ids) != len(set(ids)):
        raise ValueError("分析层实验ID不能重复")
    variable = "gridStepM" if request.kind == "convergence" else "receiverHeightM"
    experiments = [storage.get_experiment(value) for value in ids]
    if any(e.get("kind") != "simulation" or e.get("status") != "succeeded" or e.get("modelVersion") != MODEL_VERSION for e in experiments):
        raise ValueError("只支持同一物理模型的成功仿真实验")
    reference = experiments[0]["inputSnapshot"]
    normalized_hash = input_hash(reference)
    first_value = reference["radioConfig"][variable]
    values = []
    layers = []
    for experiment in experiments:
        snapshot = experiment["inputSnapshot"]
        if input_hash(snapshot) != experiment["inputHash"]:
            raise ValueError("分析层原输入哈希不一致")
        normalized = copy.deepcopy(snapshot)
        value = normalized["radioConfig"][variable]
        normalized["radioConfig"][variable] = first_value
        if input_hash(normalized) != normalized_hash:
            raise ValueError("分析层公共输入不一致：只允许改变指定网格步长或接收高度")
        values.append(value)
        layers.append({"experimentId": experiment["id"], "inputHash": experiment["inputHash"],
            "commonInputHash": experiment["commonInputHash"], "gridStepM": snapshot["radioConfig"]["gridStepM"],
            "receiverHeightM": snapshot["radioConfig"]["receiverHeightM"], "stats": copy.deepcopy(experiment["summary"])})
    if len(values) != len(set(values)):
        raise ValueError("分析层参数不能重复")
    if request.kind == "convergence" and any(right >= left for left, right in zip(values, values[1:])):
        raise ValueError("收敛分析网格步长必须按顺序严格递减")
    thresholds = request.thresholds.model_dump()
    adjacent = []
    limitations = ["门限统计仅解释当前模型和接收平面，不代表现场精度；不同网格不按索引逐点相减。"]
    for before, after in zip(layers, layers[1:]):
        a, b = before["stats"], after["stats"]
        coverage = _difference(b["coverageRatio"], a["coverageRatio"], 100.0)
        maximum = max(a["validAreaM2"], b["validAreaM2"])
        area = abs(b["validAreaM2"] - a["validAreaM2"]) / maximum if maximum > 0 else None
        within = coverage is not None and area is not None and abs(coverage) <= thresholds["coverageDifferencePp"] and area <= thresholds["validAreaDifferenceRatio"]
        adjacent.append({"fromExperimentId": before["experimentId"], "toExperimentId": after["experimentId"],
            "coverageDifferencePp": coverage, "validAreaDifferenceRatio": area,
            "rxP10DifferenceDb": _difference(b["rxP10Dbm"], a["rxP10Dbm"]),
            "sinrP10DifferenceDb": _difference(b["sinrP10Db"], a["sinrP10Db"]),
            "rateP50DifferenceBps": _difference(b["rateP50Bps"], a["rateP50Bps"]), "withinThresholds": within})
        if coverage is None or area is None:
            limitations.append("存在无有效覆盖率或两层有效面积均为零的档位，无法判定收敛。")
    converged = all(item["withinThresholds"] for item in adjacent) if request.kind == "convergence" else None
    if request.kind == "height":
        limitations.append("多高度为独立接收平面对照，不作网格收敛结论；各层有效域可能不同。")
    elif not converged:
        limitations.append("当前全部相邻档未同时满足预设门限，不能声称已经收敛。")
    return {"id": uuid.uuid4().hex, "kind": request.kind, "createdAt": now_iso(),
        "softwareVersion": software_version, "modelVersion": MODEL_VERSION, "analysisVersion": ANALYSIS_VERSION,
        "normalizedInputHash": normalized_hash, "thresholds": thresholds, "layers": layers,
        "adjacentDifferences": adjacent, "converged": converged, "limitations": list(dict.fromkeys(limitations))}
