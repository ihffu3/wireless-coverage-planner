"""FastAPI localhost service for the frozen v1 project and experiment contract."""
from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend import examples, jobs, storage
from backend.models import AnalysisGroupRequest, CalibrationImportRequest, CalibrationRequest, CalibrationVerifyRequest, OptimizationRequest, Project, ProjectCreate, SimulationRequest, now_iso

MODEL_VERSION = "engineering-v1"
from backend.version import SOFTWARE_VERSION
MAX_BODY_BYTES = 2 * 1024 * 1024
HELP_ROOT = Path(__file__).resolve().parent.parent / "docs" / "v1.1"
HELP_PAGES = {
    "user-guide": ("使用帮助", "user-guide.md"),
    "model": ("模型说明", "model-spec.md"),
    "limitations": ("已知限制", "known-limitations.md"),
    "licenses": ("第三方许可", "third-party-licenses.md"),
    "about": ("关于软件", "about.md"),
}


class RequestSizeLimitMiddleware:
    """Enforce request size even when Content-Length is absent."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            return await self.app(scope, receive, send)
        length = dict(scope.get("headers", [])).get(b"content-length")
        if length:
            try:
                if int(length) > MAX_BODY_BYTES:
                    return await self._too_large(scope, receive, send)
            except ValueError:
                pass
        messages = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > MAX_BODY_BYTES:
                    return await self._too_large(scope, receive, send)
            messages.append(message)
            if message["type"] == "http.disconnect" or not message.get("more_body", False):
                break
        index = 0

        async def replay():
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def _too_large(scope, receive, send):
        body = b'{"detail":"request body exceeds 2 MiB"}'
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


@asynccontextmanager
async def lifespan(application):
    storage.initialize()
    jobs.start()
    yield


app = FastAPI(title="Wireless Coverage Simulator", version=SOFTWARE_VERSION, lifespan=lifespan)
app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(CORSMiddleware, allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
                    allow_credentials=False, allow_methods=["GET", "POST", "PUT", "OPTIONS"],
                    allow_headers=["Content-Type"])


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Pydantic errors may contain NaN/Infinity input or exception objects in
    # ctx; neither belongs in JSON responses.
    safe_errors = [{key: error[key] for key in ("loc", "msg", "type") if key in error}
                   for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": safe_errors})


@app.get("/api/health")
def health():
    return {"status": "ready", "softwareVersion": SOFTWARE_VERSION, "modelVersion": MODEL_VERSION}


@app.get("/api/help/{page}")
def local_help(page: str):
    entry = HELP_PAGES.get(page)
    if entry is None:
        raise HTTPException(404, "帮助页面不存在")
    title, filename = entry
    try:
        markdown = (HELP_ROOT / filename).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise HTTPException(503, "帮助资料无法读取；请检查 docs 目录是否完整") from exc
    return {"title": title, "markdown": markdown,
            "softwareVersion": SOFTWARE_VERSION, "modelVersion": MODEL_VERSION}


@app.get("/api/examples")
def list_examples():
    return examples.list_examples()


@app.get("/api/examples/{example_id}")
def get_example(example_id: str):
    try:
        return examples.get_example(example_id)
    except KeyError:
        raise HTTPException(404, "示例不存在")


def _validated_project(payload: dict) -> Project:
    try:
        return Project.model_validate(payload)
    except ValidationError as exc:
        details = [{key: error[key] for key in ("loc", "msg", "type") if key in error}
                   for error in exc.errors(include_url=False)]
        raise HTTPException(422, detail=details) from exc


def _missing_to_404(action):
    try:
        return action()
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/projects")
def list_projects():
    return _missing_to_404(storage.list_projects)


@app.post("/api/projects")
def create_project(payload: ProjectCreate):
    current = now_iso()
    project = _validated_project({
        **payload.model_dump(mode="json"),
        "id": payload.id or uuid.uuid4().hex,
        "revision": 0,
        "createdAt": payload.createdAt or current,
        "updatedAt": payload.updatedAt or current,
    }).model_dump(mode="json")
    try:
        return storage.save_project(project, create=True)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    return _missing_to_404(lambda: storage.get_project(project_id))


@app.put("/api/projects/{project_id}")
def update_project(project_id: str, payload: Project):
    if payload.id != project_id:
        raise HTTPException(422, "路径 ID 必须与项目 id 一致")
    updated = payload.model_dump(mode="json")
    updated["revision"] += 1
    updated["updatedAt"] = now_iso()
    try:
        return storage.save_project(updated, expected_revision=payload.revision)
    except KeyError as exc:
        raise HTTPException(404, "项目不存在") from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/projects/import")
async def import_project(request: Request):
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(422, "导入文件不是有效 JSON") from exc
    project = _validated_project(payload).model_dump(mode="json")
    project["id"] = uuid.uuid4().hex
    project["revision"] = 0
    project["createdAt"] = project["updatedAt"] = now_iso()
    try:
        return storage.save_project(project, create=True)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/projects/{project_id}/export")
def export_project(project_id: str):
    project = _missing_to_404(lambda: storage.get_project(project_id))
    content = json.dumps(project, ensure_ascii=False, allow_nan=False, indent=2)
    return Response(content, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{project_id}.json"'})


@app.post("/api/simulations")
def submit_simulation(payload: SimulationRequest):
    return jobs.submit_simulation(payload.project.model_dump(mode="json"), payload.seed)


@app.post("/api/optimizations")
def submit_optimization(payload: OptimizationRequest):
    try:
        return jobs.submit_optimization(payload.model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(404, "基准实验不存在") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    try:
        return jobs.get(job_id)
    except KeyError as exc:
        raise HTTPException(404, "任务不存在") from exc


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    try:
        return jobs.cancel(job_id)
    except KeyError as exc:
        raise HTTPException(404, "任务不存在") from exc


@app.get("/api/experiment-summaries")
def list_experiment_summaries(limit: int = Query(25, ge=1, le=100), cursor: str | None = Query(None, max_length=4096), projectId: str | None = None, kind: str | None = None):
    try:
        return storage.list_experiment_summaries(limit=limit, cursor=cursor, project_id=projectId, kind=kind)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/experiments")
def list_experiments():
    return storage.list_experiments()


@app.post("/api/analysis-groups")
def create_analysis_group(payload: AnalysisGroupRequest):
    from backend.analysis_groups import create_group
    try:
        record = create_group(payload, software_version=SOFTWARE_VERSION)
        return storage.save_analysis_record("analysis-group", record["id"], record)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/analysis-groups")
def list_analysis_groups():
    return storage.list_analysis_records("analysis-group")


@app.get("/api/analysis-groups/{record_id}")
def get_analysis_group(record_id: str):
    return _missing_to_404(lambda: storage.get_analysis_record("analysis-group", record_id))


@app.get("/api/analysis-groups/{record_id}/export")
def export_analysis_group(record_id: str):
    record = get_analysis_group(record_id)
    return Response(json.dumps(record, ensure_ascii=False, allow_nan=False, indent=2), media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="analysis-{record["id"]}.json"'})


@app.get("/api/calibrations/template")
def calibration_template():
    from backend.calibration import MEASUREMENT_FIELDS
    return Response((",".join(MEASUREMENT_FIELDS) + "\r\n").encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="measurement-template.csv"'})


@app.post("/api/calibrations/import")
def import_measurements(payload: CalibrationImportRequest):
    from backend.calibration import parse_measurements_csv, validate_measurements
    try:
        rows = parse_measurements_csv(payload.csv.encode("utf-8"))
        rows = validate_measurements(payload.project.model_dump(), rows)
        return {"measurements": rows, "rowCount": len(rows)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/calibrations/preview")
def preview_calibration(payload: CalibrationRequest):
    from backend.calibration import preview_calibration as compute_preview
    from backend.engine import _walk_finite
    try:
        record = compute_preview(payload.project.model_dump(), [row.model_dump() for row in payload.measurements],
            seed=payload.seed, validation_fraction=payload.validationFraction, synthetic=payload.synthetic)
        record.update(calibrationId=uuid.uuid4().hex, createdAt=now_iso(), softwareVersion=SOFTWARE_VERSION, modelVersion=MODEL_VERSION)
        _walk_finite(record, "calibration")
        return storage.save_analysis_record("calibration", record["calibrationId"], record)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/calibrations")
def list_calibrations():
    return storage.list_analysis_records("calibration")


@app.get("/api/calibrations/{record_id}")
def get_calibration(record_id: str):
    return _missing_to_404(lambda: storage.get_analysis_record("calibration", record_id))


@app.get("/api/calibrations/{record_id}/export")
def export_calibration(record_id: str):
    record = get_calibration(record_id)
    return Response(json.dumps(record, ensure_ascii=False, allow_nan=False, indent=2), media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="calibration-{record["calibrationId"]}.json"'})


@app.post("/api/calibrations/{record_id}/verify")
def verify_calibration(record_id: str, payload: CalibrationVerifyRequest):
    from backend.engine import input_hash
    record = get_calibration(record_id)
    current_hash = input_hash(payload.project.model_dump())
    return {"matches": current_hash == record["inputHash"], "inputHash": current_hash, "expectedInputHash": record["inputHash"]}


@app.get("/api/experiments/{experiment_id}")
def get_experiment(experiment_id: str):
    return _missing_to_404(lambda: storage.get_experiment(experiment_id))


@app.get("/api/experiments/{experiment_id}/result")
def get_experiment_result(experiment_id: str):
    return _missing_to_404(lambda: storage.get_experiment_result(experiment_id))


@app.get("/api/experiments/{experiment_id}/export")
def export_experiment(experiment_id: str, format: str = "json"):
    if format not in {"json", "csv", "html", "png"}:
        raise HTTPException(422, "format 必须是 json、csv、html 或 png")
    experiment = _missing_to_404(lambda: storage.get_experiment(experiment_id))
    result = _missing_to_404(lambda: storage.get_experiment_result(experiment_id))
    try:
        from backend import exports
    except ImportError as exc:
        raise HTTPException(501, "实验导出模块尚未就绪") from exc
    return exports.export_experiment(experiment, result, format)


frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000)
