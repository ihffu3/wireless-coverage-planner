"""Deterministic candidate-site optimizer using the shared radio simulator."""

from __future__ import annotations

import copy
import math
import random
import time
from typing import Any, Callable

from backend.engine import ComputationCancelled, common_hash, _validate_project
from backend.evaluation import EvaluationContext


_DEFAULT_ANTENNA = {
    "kind": "omni", "gainDbi": 2.0, "azimuthDeg": 0.0, "downtiltDeg": 0.0,
    "hpbwHDeg": 360.0, "hpbwVDeg": 180.0, "maxAttenuationDb": 30.0,
}


class _SearchStopped(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def _settings(settings: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(settings, dict):
        raise ValueError("settings must be an object")
    result = {
        "maxStations": settings.get("maxStations", 3),
        "maxEvaluations": settings.get("maxEvaluations", 300),
        "timeLimitSeconds": settings.get("timeLimitSeconds", 60.0),
        "coverageTarget": settings.get("coverageTarget", 0.95),
        "tolerance": settings.get("tolerance", 1e-9),
        "strategy": settings.get("strategy", "legacy"),
        "seed": settings.get("seed", 0),
        "startCount": settings.get("startCount", 4),
    }
    if "baselineId" in settings:
        result["baselineId"] = settings["baselineId"]
    for key in ("maxStations", "maxEvaluations"):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"settings.{key} must be an integer")
    if not 0 <= result["maxStations"] <= 100:
        raise ValueError("settings.maxStations must be between 0 and 100")
    if not 1 <= result["maxEvaluations"] <= 100000:
        raise ValueError("settings.maxEvaluations must be between 1 and 100000")
    for key, lower, upper, lower_open in (("timeLimitSeconds", 0.0, 3600.0, True),
                                           ("coverageTarget", 0.0, 1.0, False),
                                           ("tolerance", 0.0, 1.0, False)):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"settings.{key} must be a finite number")
        if (value <= lower if lower_open else value < lower) or value > upper:
            raise ValueError(f"settings.{key} is outside its allowed range")
        result[key] = float(value)
    if "baselineId" in result and (not isinstance(result["baselineId"], str) or not result["baselineId"]):
        raise ValueError("settings.baselineId must be a nonempty string")
    if result["strategy"] not in ("legacy", "multistart"):
        raise ValueError("settings.strategy must be 'legacy' or 'multistart'")
    if type(result["seed"]) is not int:
        raise ValueError("settings.seed must be an integer")
    if type(result["startCount"]) is not int or not 1 <= result["startCount"] <= 16:
        raise ValueError("settings.startCount must be an integer between 1 and 16")
    return result


def _same_number(left: Any, right: Any) -> bool:
    try:
        return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-9)
    except (TypeError, ValueError):
        return False


def _baseline_placements(project: dict, candidate_by_id: dict[str, dict], max_stations: int):
    enabled = [station for station in project["scene"]["stations"] if station.get("enabled") is True]
    notes: list[str] = []
    if len(enabled) > max_stations:
        notes.append(f"启用人工站数 {len(enabled)} 超过站数上限 {max_stations}")
    placements = []
    seen = set()
    for station in enabled:
        station_id = station.get("id")
        candidate = candidate_by_id.get(station_id)
        if station_id in seen:
            notes.append(f"人工站 {station_id} 重复")
            continue
        seen.add(station_id)
        if candidate is None:
            notes.append(f"人工站 {station_id} 不属于候选集")
            continue
        if not all(_same_number(station.get(key), candidate[key]) for key in ("x", "y", "z")):
            notes.append(f"人工站 {station_id} 坐标与候选点不符")
        if not any(_same_number(station.get("txPowerDbm"), power) for power in candidate["allowedPowerDbm"]):
            notes.append(f"人工站 {station_id} 发射功率不在候选档位中")
        ant = station.get("antenna") or {}
        if ant.get("kind") != "omni" or not _same_number(ant.get("gainDbi"), 2.0):
            notes.append(f"人工站 {station_id} 天线不符合全向 2 dBi 基准")
        if not _same_number(station.get("feederLossDb"), 0.0):
            notes.append(f"人工站 {station_id} 馈线损耗不为 0 dB")
        if (all(_same_number(station.get(key), candidate[key]) for key in ("x", "y", "z"))
                and any(_same_number(station.get("txPowerDbm"), power) for power in candidate["allowedPowerDbm"])
                and ant.get("kind") == "omni" and _same_number(ant.get("gainDbi"), 2.0)
                and _same_number(station.get("feederLossDb"), 0.0)):
            placements.append((station_id, float(station["txPowerDbm"])))
    placements.sort()
    return not notes, placements, notes


def _coverage(stats: dict) -> float:
    value = stats.get("coverageRatio")
    return -1.0 if value is None else float(value)


def _sinr(stats: dict) -> float:
    value = stats.get("sinrP10Db")
    return -math.inf if value is None else float(value)


def _better(left: dict, right: dict, coverage_tolerance: float) -> bool:
    lc, rc = _coverage(left["stats"]), _coverage(right["stats"])
    if abs(lc - rc) > coverage_tolerance:
        return lc > rc
    ls, rs = _sinr(left["stats"]), _sinr(right["stats"])
    if abs(ls - rs) > 1e-9:
        return ls > rs
    lp, rp = float(left["stats"]["totalPowerMw"]), float(right["stats"]["totalPowerMw"])
    if abs(lp - rp) > 1e-9:
        return lp < rp
    if abs(left["cost"] - right["cost"]) > 1e-9:
        return left["cost"] < right["cost"]
    return (left["ids"], left["powers"]) < (right["ids"], right["powers"])


def _stations_for(placements: tuple[tuple[str, float], ...], candidate_by_id: dict[str, dict]) -> list[dict]:
    result = []
    for candidate_id, power in placements:
        c = candidate_by_id[candidate_id]
        result.append({
            "id": c["id"], "name": c.get("name", c["id"]),
            "x": float(c["x"]), "y": float(c["y"]), "z": float(c["z"]),
            "enabled": True, "txPowerDbm": float(power), "feederLossDb": 0.0,
            "antenna": dict(_DEFAULT_ANTENNA),
        })
    return result


def optimize(project: dict, settings: dict, progress: Callable[[float, str], None] | None = None,
             cancelled: Callable[[], bool] | None = None, *, context: EvaluationContext | None = None) -> dict[str, Any]:
    """Search candidate locations/power levels with a legal incumbent at all times.

    Every candidate configuration is scored by ``engine.simulate`` so joint
    interference and the final result use precisely the same model as baseline.
    """
    started = time.monotonic()
    _validate_project(project, cancelled=cancelled)
    evaluation_context = context if context is not None else EvaluationContext()
    cfg = _settings(settings)
    candidates = project.get("scene", {}).get("candidates", [])
    candidate_by_id = {c["id"]: c for c in candidates}
    candidate_by_id = dict(sorted(candidate_by_id.items()))
    baseline_feasible, baseline_placements, notes = _baseline_placements(
        project, candidate_by_id, cfg["maxStations"])
    baseline_station_count = sum(station.get("enabled") is True for station in project["scene"]["stations"])
    k = min(cfg["maxStations"], len(candidate_by_id))
    evaluations = 0
    cache: dict[tuple[tuple[str, float], ...], dict] = {}
    trace: list[dict] = []
    best: dict | None = None
    stop_reason: str | None = None

    def check_cancelled() -> None:
        if cancelled and cancelled():
            raise ComputationCancelled("optimization cancelled")

    def check_deadline() -> None:
        if time.monotonic() - started >= cfg["timeLimitSeconds"]:
            raise _SearchStopped("time-limit")

    def project_for(placements: tuple[tuple[str, float], ...]) -> dict:
        value = copy.deepcopy(project)
        value["scene"]["stations"] = _stations_for(placements, candidate_by_id)
        return value

    def placement_cost(placements: tuple[tuple[str, float], ...]) -> float:
        return sum(float(candidate_by_id[cid]["cost"]) for cid, _ in placements)

    def record_trace(stage: str, evaluation: int, incumbent: dict) -> None:
        stats = incumbent["stats"]
        trace.append({
            "evaluation": evaluation, "stage": stage,
            "coverageRatio": stats["coverageRatio"],
            "sinrP10Db": stats["sinrP10Db"],
            "totalPowerMw": float(stats["totalPowerMw"]),
            "cost": float(incumbent["cost"]),
            "stationIds": list(incumbent["ids"]),
        })

    def evaluate(placements, stage: str) -> dict:
        nonlocal evaluations, best
        check_cancelled()
        # A cache hit is free in evaluation count, but it is still part of the
        # bounded search and must not let a cached-only trajectory evade time.
        check_deadline()
        placements = tuple(sorted((str(cid), float(power)) for cid, power in placements))
        if placements in cache:
            return cache[placements]
        if evaluations >= cfg["maxEvaluations"]:
            raise _SearchStopped("evaluation-budget")
        stats = evaluation_context.score(project_for(placements), cancelled=cancelled)
        evaluations += 1
        entry = {
            "placements": placements, "ids": tuple(cid for cid, _ in placements),
            "powers": tuple(power for _, power in placements),
            "cost": placement_cost(placements), "stats": stats,
        }
        cache[placements] = entry
        if best is None or _better(entry, best, cfg["tolerance"]):
            best = entry
        record_trace(stage, evaluations, best)
        if progress:
            progress(min(evaluations / cfg["maxEvaluations"], 0.999999), stage)
        return entry

    def extend(placements, cid, power):
        return tuple(sorted((*placements, (cid, float(power)))))

    if progress:
        progress(0.0, "baseline")
    check_cancelled()
    # A valid baseline is the first legal incumbent. Otherwise start from the
    # valid empty deployment; the actual user baseline is still reported below.
    initial = tuple(baseline_placements) if baseline_feasible else ()
    try:
        initial_entry = evaluate(initial, "baseline" if baseline_feasible else "legal-fallback")
    except _SearchStopped as stopped:
        # The initial legal configuration must be evaluated to produce a result.
        # With maxEvaluations>=1 this only occurs if the wall-time limit is
        # already spent before evaluation; let that one deterministic seed run.
        if stopped.reason == "time-limit" and evaluations == 0:
            stats = evaluation_context.score(project_for(initial), cancelled=cancelled)
            evaluations = 1
            initial_entry = {
                "placements": initial, "ids": tuple(cid for cid, _ in initial),
                "powers": tuple(power for _, power in initial), "cost": placement_cost(initial),
                "stats": stats,
            }
            cache[initial] = initial_entry
            best = initial_entry
            record_trace("legal-fallback", evaluations, best)
        else:
            raise
    if baseline_feasible:
        baseline_stats = copy.deepcopy(initial_entry["stats"])
    else:
        baseline_stats = evaluation_context.score(project, cancelled=cancelled)

    path = initial
    try:
        # Greedy construction explores each layer with the full joint model.
        # The construction path may pass through a worse intermediate set;
        # the saved incumbent never regresses.
        for _ in range(len(path), k):
            path_ids = {cid for cid, _ in path}
            extension_best = None
            for cid, candidate in candidate_by_id.items():
                if cid in path_ids:
                    continue
                for power in sorted(float(value) for value in candidate["allowedPowerDbm"]):
                    entry = evaluate(extend(path, cid, power), "greedy-add")
                    if extension_best is None or _better(entry, extension_best, cfg["tolerance"]):
                        extension_best = entry
            if extension_best is None:
                break
            path = extension_best["placements"]

        # Best-improvement local search over one-site swaps and discrete power
        # changes. All comparisons include full co-channel interference.
        while True:
            check_cancelled()
            current = best
            current_ids = {cid for cid, _ in current["placements"]}
            neighbors_best = current
            for index, (cid, old_power) in enumerate(current["placements"]):
                candidate = candidate_by_id[cid]
                # Removal is a legal one-station change and is necessary when
                # an added co-channel transmitter hurts the joint objective.
                neighbor = current["placements"][:index] + current["placements"][index + 1:]
                entry = evaluate(neighbor, "local-remove")
                if _better(entry, neighbors_best, cfg["tolerance"]):
                    neighbors_best = entry
                for power in sorted(float(value) for value in candidate["allowedPowerDbm"]):
                    if _same_number(power, old_power):
                        continue
                    neighbor = current["placements"][:index] + ((cid, power),) + current["placements"][index + 1:]
                    entry = evaluate(neighbor, "local-power")
                    if _better(entry, neighbors_best, cfg["tolerance"]):
                        neighbors_best = entry
                for replacement_id, replacement in candidate_by_id.items():
                    if replacement_id in current_ids:
                        continue
                    for power in sorted(float(value) for value in replacement["allowedPowerDbm"]):
                        neighbor = current["placements"][:index] + ((replacement_id, power),) + current["placements"][index + 1:]
                        neighbor = tuple(sorted(neighbor))
                        entry = evaluate(neighbor, "local-swap")
                        if _better(entry, neighbors_best, cfg["tolerance"]):
                            neighbors_best = entry
            if best is current:
                break
    except _SearchStopped as stopped:
        stop_reason = stopped.reason

    # The complete legacy algorithm above is the quality floor for both
    # strategies. Multi-start trajectories share its cache, unique evaluation
    # count, deadline, and monotonic global incumbent.
    legacy_evaluations = evaluations
    actual_starts = 1
    if cfg["strategy"] == "multistart" and stop_reason is None and candidate_by_id and k > 0:
        rng = random.Random(cfg["seed"])
        # The legacy seed and its local-search incumbent represent the first
        # start. A scored greedy intermediate is not a completed local start.
        # Other cached configurations may still initialize distinct local
        # trajectories, whose complete neighborhoods differ from legacy's.
        seen_starts: set[tuple[tuple[str, float], ...]] = {initial, best["placements"]}

        def improve_from_start(start_entry: dict) -> None:
            current = start_entry
            visited = {current["placements"]}
            while True:
                check_cancelled()
                check_deadline()
                placements = current["placements"]
                current_ids = {cid for cid, _ in placements}
                next_entry = None

                # Each trajectory keeps its own incumbent. A deterministic
                # first-improvement walk allows removal to free capacity for a
                # later add while still considering every neighborhood type.
                for index, (_cid, _old_power) in enumerate(placements):
                    removed = placements[:index] + placements[index + 1:]
                    entry = evaluate(removed, "multi-remove")
                    if _better(entry, current, cfg["tolerance"]):
                        next_entry = entry
                        break

                if next_entry is None and len(placements) < k:
                    for candidate_id, candidate in candidate_by_id.items():
                        if candidate_id in current_ids:
                            continue
                        for power in sorted(float(value) for value in candidate["allowedPowerDbm"]):
                            entry = evaluate(extend(placements, candidate_id, power), "multi-add")
                            if _better(entry, current, cfg["tolerance"]):
                                next_entry = entry
                                break
                        if next_entry is not None:
                            break

                if next_entry is None:
                    for index, (cid, old_power) in enumerate(placements):
                        candidate = candidate_by_id[cid]
                        for power in sorted(float(value) for value in candidate["allowedPowerDbm"]):
                            if _same_number(power, old_power):
                                continue
                            neighbor = placements[:index] + ((cid, power),) + placements[index + 1:]
                            entry = evaluate(neighbor, "multi-power")
                            if _better(entry, current, cfg["tolerance"]):
                                next_entry = entry
                                break
                        if next_entry is not None:
                            break

                if next_entry is None:
                    for index, (_cid, _old_power) in enumerate(placements):
                        for replacement_id, replacement in candidate_by_id.items():
                            if replacement_id in current_ids:
                                continue
                            for power in sorted(float(value) for value in replacement["allowedPowerDbm"]):
                                neighbor = placements[:index] + ((replacement_id, power),) + placements[index + 1:]
                                neighbor = tuple(sorted(neighbor))
                                entry = evaluate(neighbor, "multi-swap")
                                if _better(entry, current, cfg["tolerance"]):
                                    next_entry = entry
                                    break
                            if next_entry is not None:
                                break
                        if next_entry is not None:
                            break

                if next_entry is None or next_entry["placements"] in visited:
                    return
                visited.add(next_entry["placements"])
                current = next_entry

        try:
            for _ in range(1, cfg["startCount"]):
                check_cancelled()
                check_deadline()
                if evaluations >= cfg["maxEvaluations"]:
                    raise _SearchStopped("evaluation-budget")

                # A seeded permutation supplies reproducible, independent
                # full-size candidate sets. Power levels are independently
                # selected from each candidate's legal discrete options.
                start = None
                for _attempt in range(32):
                    shuffled = list(candidate_by_id)
                    rng.shuffle(shuffled)
                    selected = shuffled[:min(k, len(shuffled))]
                    proposal = tuple(sorted(
                        (cid, float(rng.choice(candidate_by_id[cid]["allowedPowerDbm"])))
                         for cid in selected
                    ))
                    if proposal not in seen_starts:
                        start = proposal
                        seen_starts.add(proposal)
                        break
                if start is None:
                    break

                start_entry = evaluate(start, "multi-start")
                actual_starts += 1
                improve_from_start(start_entry)
        except _SearchStopped as stopped:
            stop_reason = stopped.reason

    if stop_reason is None:
        if not candidate_by_id:
            stop_reason = "no-candidates"
        elif best["stats"]["coverageRatio"] is not None and best["stats"]["coverageRatio"] + cfg["tolerance"] >= cfg["coverageTarget"]:
            stop_reason = "target-reached"
        elif best["stats"]["status"] == "no-valid-points":
            stop_reason = "no-valid-points"
        else:
            # The heuristic found no local improvement with a remaining target
            # gap; this does not claim that the target is globally impossible.
            stop_reason = "local-optimum-target-gap"

    final_stats = copy.deepcopy(best["stats"])
    chosen_ids = [cid for cid, _ in best["placements"]]
    feasible = bool(len(chosen_ids) <= k and len(chosen_ids) == len(set(chosen_ids))
                    and all(cid in candidate_by_id and any(_same_number(power, allowed)
                                                           for allowed in candidate_by_id[cid]["allowedPowerDbm"])
                            for cid, power in best["placements"]))
    target_reached = bool(final_stats["coverageRatio"] is not None
                          and final_stats["coverageRatio"] + cfg["tolerance"] >= cfg["coverageTarget"])
    target_gap = (max(0.0, cfg["coverageTarget"] - float(final_stats["coverageRatio"]))
                  if final_stats["coverageRatio"] is not None else None)
    final_result = evaluation_context.materialize(project_for(best["placements"]), cancelled=cancelled)
    fair_comparison = bool(baseline_feasible and common_hash(project) == final_result["commonInputHash"])
    if baseline_station_count != len(best["placements"]):
        notes.append(
            f"人工基准 {baseline_station_count} 站与优化方案 {len(best['placements'])} 站数量不同；"
            "总功率与候选成本不是同站数对比，候选成本为成本权重之和且不代表货币。"
        )
    elif baseline_feasible:
        notes.append("候选成本为成本权重之和，不代表货币。")
    elapsed_after_finalization = time.monotonic() - started
    finalization_overrun = elapsed_after_finalization >= cfg["timeLimitSeconds"]
    if finalization_overrun:
        if stop_reason != "time-limit":
            notes.append("搜索后必须完成合法最终结果物化；物化完成时已超过 timeLimitSeconds，stopReason 标记为 time-limit。该预算不是硬实时截止。")
        else:
            notes.append("已超过 timeLimitSeconds；为返回完整合法结果，仍完成最终物化后退出。该预算不是硬实时截止。")
        stop_reason = "time-limit"
    improved = bool(fair_comparison and _better(best, initial_entry, cfg["tolerance"]))
    result = {
        "stations": _stations_for(best["placements"], candidate_by_id),
        "stats": final_stats,
        "baselineStats": baseline_stats,
        "baselineFeasible": baseline_feasible,
        "fairComparison": fair_comparison,
        "comparisonNotes": notes,
        "feasible": feasible,
        "targetReached": target_reached,
        "targetGap": target_gap,
        "improved": improved,
        "stopReason": stop_reason,
        "evaluations": evaluations,
        "bestSoFarTrace": trace,
        "result": final_result,
        "algorithmVersion": "legacy-v1" if cfg["strategy"] == "legacy" else "multistart-v1.1",
        "strategy": cfg["strategy"],
        "seed": cfg["seed"],
        "requestedStarts": 1 if cfg["strategy"] == "legacy" else cfg["startCount"],
        "actualStarts": actual_starts,
        "budget": {
            "maxEvaluations": cfg["maxEvaluations"],
            "timeLimitSeconds": cfg["timeLimitSeconds"],
            "legacyEvaluations": legacy_evaluations,
        },
    }
    if context is not None:
        result["evaluationDiagnostics"] = {
            **evaluation_context.diagnostics(),
            "elapsedSeconds": elapsed_after_finalization,
            "timeLimitSeconds": cfg["timeLimitSeconds"],
            "minimumResultOverBudget": finalization_overrun,
        }
    if "baselineId" in cfg:
        result["baselineId"] = cfg["baselineId"]
    if progress:
        progress(1.0, stop_reason)
    return result
