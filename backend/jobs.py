"""Persistent single-worker task queue. Numerical modules are loaded only in the worker."""
from __future__ import annotations

import copy
import json
import queue
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from backend import storage

from backend.version import SOFTWARE_VERSION
MODEL_VERSION = "engineering-v1"
_queue: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None
_guard = threading.RLock()
_cancel_events: dict[str, threading.Event] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _engine_hashes(project: dict) -> tuple[str, str]:
    # Keep app startup independent of the numerical stack; use its canonical
    # input definition as soon as an actual calculation is requested.
    from backend.engine import common_hash, input_hash
    return input_hash(project), common_hash(project)


def _optimization_key(project: dict, request: dict) -> str:
    import hashlib
    input_digest, _ = _engine_hashes(project)
    value = {"kind": "optimization", "inputHash": input_digest,
             "baselineId": request["baselineId"], "settings": request}
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _public(job: dict) -> dict:
    return {key: job[key] for key in ("id", "kind", "status", "progress", "stage", "experimentId", "error")}


def start() -> None:
    global _worker
    storage.initialize()
    with _guard:
        if _worker and _worker.is_alive():
            return
        _worker = threading.Thread(target=_run, name="wireless-compute-worker", daemon=True)
        _worker.start()


def _enqueue(kind: str, input_data: dict, project: dict, dedupe_hash: str) -> dict:
    storage.initialize()
    with _guard:
        existing = storage.find_active_job(dedupe_hash)
        if existing:
            return {"jobId": existing["id"]}
        now = _now()
        job_id = uuid.uuid4().hex
        record = {"id": job_id, "kind": kind, "status": "queued", "progress": 0.0,
                  "stage": "queued", "experimentId": None, "error": None,
                  "inputHash": dedupe_hash, "input": input_data,
                  "createdAt": now, "updatedAt": now}
        storage.create_job(record)
        _cancel_events[job_id] = threading.Event()
        _queue.put(job_id)
    return {"jobId": job_id}


def submit_simulation(project: dict, seed: int = 0) -> dict:
    snap = copy.deepcopy(project)
    digest, _ = _engine_hashes(snap)
    return _enqueue("simulation", {"project": snap, "seed": seed}, snap, digest)


def submit_optimization(request: dict) -> dict:
    baseline = storage.get_experiment(request["baselineId"])
    if baseline["kind"] != "simulation":
        raise ValueError("基准实验必须是仿真实验")
    project = copy.deepcopy(baseline["inputSnapshot"])
    input_data = {"settings": copy.deepcopy(request), "project": project, "baselineId": baseline["id"]}
    digest = _optimization_key(project, request)
    return _enqueue("optimization", input_data, project, digest)


def get(job_id: str) -> dict:
    return _public(storage.get_job(job_id))


def cancel(job_id: str) -> dict:
    job = storage.get_job(job_id)
    if job["status"] in {"queued", "running"}:
        with _guard:
            event = _cancel_events.get(job_id)
            if event:
                event.set()
        if job["status"] == "queued":
            job = storage.update_job(job_id, status="cancelled", stage="cancelled", error=None, updatedAt=_now())
    return _public(job)


def _update_progress(job_id: str, value: float, stage: str) -> None:
    if not 0 <= float(value) <= 1:
        raise ValueError("计算模块返回了非法进度")
    storage.update_job(job_id, progress=float(value), stage=str(stage)[:120], updatedAt=_now())


def _run_one(job: dict, cancelled: threading.Event) -> None:
    job_id, kind, payload = job["id"], job["kind"], job["input"]
    if cancelled.is_set():
        return
    storage.update_job(job_id, status="running", stage="starting", updatedAt=_now())
    try:
        if kind == "simulation":
            # Deliberately lazy: API can start while the numerical module is developed.
            from backend.engine import ComputationCancelled, simulate
            result = simulate(payload["project"],
                              progress=lambda v, s: _update_progress(job_id, v, s),
                              cancelled=cancelled.is_set)
            experiment_kind = "simulation"
            project = payload["project"]
            seed = payload["seed"]
        elif kind == "optimization":
            from backend.optimizer import ComputationCancelled, optimize
            settings = dict(payload["settings"])
            settings["baselineId"] = payload["baselineId"]
            result = optimize(payload["project"], settings,
                              progress=lambda v, s: _update_progress(job_id, v, s),
                              cancelled=cancelled.is_set)
            experiment_kind = "optimization"
            project = payload["project"]
            seed = settings.get("seed", 0)
        else:
            raise ValueError("不支持的任务类型")
        if cancelled.is_set():
            storage.update_job(job_id, status="cancelled", stage="cancelled", updatedAt=_now())
            return
        if not isinstance(result, dict) or not isinstance(result.get("stats"), dict):
            raise ValueError("计算模块未返回符合契约的结果")
        created = _now()
        experiment_id = uuid.uuid4().hex
        grid_result = result.get("result", result) if experiment_kind == "optimization" else result
        input_hash, common_input_hash = grid_result.get("inputHash"), grid_result.get("commonInputHash")
        if not isinstance(input_hash, str) or not isinstance(common_input_hash, str):
            raise ValueError("计算模块未返回 inputHash/commonInputHash")
        experiment = {
            "id": experiment_id, "kind": experiment_kind, "inputHash": input_hash,
            "commonInputHash": common_input_hash, "projectId": project["id"],
            "inputSnapshot": copy.deepcopy(project), "seed": seed,
            "softwareVersion": SOFTWARE_VERSION, "modelVersion": MODEL_VERSION,
            "createdAt": created, "status": "succeeded", "summary": result["stats"],
        }
        if experiment_kind == "optimization":
            experiment["baselineId"] = payload["baselineId"]
            experiment["optimizationSettings"] = copy.deepcopy(payload["settings"])
        storage.commit_experiment(experiment, result, job_id)
    except BaseException as exc:
        from importlib import import_module
        # ComputationCancelled may be supplied by the optional numerical module.
        if exc.__class__.__name__ == "ComputationCancelled" or cancelled.is_set():
            try:
                storage.update_job(job_id, status="cancelled", stage="cancelled", updatedAt=_now())
            except KeyError:
                pass
            return
        message = str(exc).strip() or exc.__class__.__name__
        storage.update_job(job_id, status="failed", stage="failed", error=message[:500], updatedAt=_now())


def _run() -> None:
    while True:
        job_id = _queue.get()
        try:
            if job_id is None:
                return
            job = storage.get_job(job_id)
            with _guard:
                event = _cancel_events.setdefault(job_id, threading.Event())
            if job["status"] in {"queued", "running"}:
                _run_one(job, event)
        except (KeyError, RuntimeError):
            pass
        finally:
            with _guard:
                _cancel_events.pop(job_id, None)
            _queue.task_done()


def reset_for_tests() -> None:
    global _queue, _worker
    with _guard:
        old_queue, old_worker = _queue, _worker
        if old_worker and old_worker.is_alive():
            old_queue.put(None)
    if old_worker and old_worker.is_alive():
        old_worker.join(timeout=2)
    with _guard:
        _queue = queue.Queue()
        _cancel_events.clear()
        _worker = None
