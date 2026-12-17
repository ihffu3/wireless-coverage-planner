"""SQLite metadata plus atomic JSON snapshots, scoped to the local data directory."""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .pagination import decode_cursor, encode_cursor, validate_filters, validate_limit

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_root: Path | None = None


def _data_root() -> Path:
    configured = os.environ.get("WIRELESS_DATA_DIR")
    return Path(configured).expanduser().resolve() if configured else Path(__file__).resolve().parent.parent / "data"


def initialize() -> None:
    global _conn, _root
    with _lock:
        root = _data_root()
        root.mkdir(parents=True, exist_ok=True)
        if _conn is not None and _root == root:
            return
        if _conn is not None:
            _conn.close()
        _root = root
        _conn = sqlite3.connect(root / "wireless.sqlite3", check_same_thread=False, timeout=30)
        _conn.row_factory = sqlite3.Row
        try:
            existing_tables = {row[0] for row in _conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            had_experiments_table = "experiments" in existing_tables
            if "analysis_records" not in existing_tables and existing_tables.intersection({"projects", "jobs", "experiments"}):
                _backup_before_analysis_schema(_conn, root, existing_tables)
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL, file TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                    progress REAL NOT NULL, stage TEXT NOT NULL, experiment_id TEXT,
                    error TEXT, input_hash TEXT NOT NULL, input_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS jobs_dedupe ON jobs(input_hash, status);
                CREATE TABLE IF NOT EXISTS experiments (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                    input_hash TEXT NOT NULL, input_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
                    file TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analysis_records (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, file TEXT NOT NULL,
                    metadata_json TEXT NOT NULL, created_at TEXT NOT NULL
                );
            """)
            if had_experiments_table:
                indexes = {row[0] for row in _conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
                if "experiments_created_id" not in indexes:
                    tables = {row[0] for row in _conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    _backup_before_experiment_index(_conn, root, tables)
                    _conn.execute("CREATE INDEX experiments_created_id ON experiments(created_at DESC,id ASC)")
            else:
                _conn.execute("CREATE INDEX IF NOT EXISTS experiments_created_id ON experiments(created_at DESC,id ASC)")
            _conn.execute("UPDATE jobs SET status='interrupted', stage='interrupted', error='服务重启时任务尚未完成', updated_at=datetime('now') WHERE status IN ('queued','running')")
            _conn.commit()
        except Exception:
            if _conn is not None:
                _conn.close()
            _conn = None
            _root = None
            raise


def _backup_before_analysis_schema(conn: sqlite3.Connection, root: Path, tables: set[str]) -> None:
    _backup_before_additive_change(conn, root, tables, prefix="pre-analysis",
                                   reason="before additive analysis_records schema")


def _backup_before_experiment_index(conn: sqlite3.Connection, root: Path, tables: set[str]) -> None:
    _backup_before_additive_change(conn, root, tables, prefix="pre-pagination",
                                   reason="before additive experiment summary index")


def _backup_before_additive_change(conn: sqlite3.Connection, root: Path, tables: set[str], *, prefix: str,
                                   reason: str) -> None:
    """Consistent SQLite backup plus every referenced immutable JSON snapshot."""
    folder = root / "migration-backups" / f"{prefix}-{uuid.uuid4().hex}"
    folder.mkdir(parents=True)
    with sqlite3.connect(folder / "wireless.sqlite3") as backup:
        conn.backup(backup)
        if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("迁移前数据库备份完整性检查失败")
    files = []
    for table in ("projects", "experiments", "analysis_records"):
        if table not in tables:
            continue
        for row in conn.execute(f"SELECT file FROM {table}"):
            source = _resolve_stored_path(row[0])
            relative = source.relative_to(root)
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            files.append({"path": relative.as_posix(), "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    files.append({"path": "wireless.sqlite3", "sha256": hashlib.sha256((folder / "wireless.sqlite3").read_bytes()).hexdigest()})
    _atomic_json(folder / "backup-manifest.json", {"reason": reason, "files": files})


def _db() -> sqlite3.Connection:
    if _conn is None:
        initialize()
    assert _conn is not None
    return _conn


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError("数据文件不存在") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("数据文件损坏") from exc


def _file_for(folder: str, safe_id: str) -> Path:
    # IDs have already passed the safe-ID schema; resolve only fixed subdirectories.
    assert _root is not None
    return _root / folder / f"{safe_id}.json"


def _store_path(path: Path) -> str:
    assert _root is not None
    return path.resolve().relative_to(_root).as_posix()


def _resolve_stored_path(value: str) -> Path:
    """Resolve a DB reference inside the current data root; support in-root legacy paths."""
    assert _root is not None
    raw = Path(value)
    resolved = raw.resolve() if raw.is_absolute() else (_root / raw).resolve()
    try:
        resolved.relative_to(_root)
    except ValueError as exc:
        raise ValueError("数据引用位于当前数据目录之外") from exc
    return resolved


def save_project(project: dict, *, expected_revision: int | None = None, create: bool = False) -> dict:
    with _lock:
        conn = _db()
        row = conn.execute("SELECT revision FROM projects WHERE id=?", (project["id"],)).fetchone()
        if create and row:
            raise ValueError("项目 ID 已存在")
        if not create:
            if not row:
                raise KeyError("项目不存在")
            if row["revision"] != expected_revision:
                raise RuntimeError("项目 revision 冲突")
        # Every revision gets its own snapshot path. A crash after file replace
        # but before SQLite commit leaves the previous registered revision intact.
        path = _file_for("projects", f"{project['id']}-r{project['revision']}")
        _atomic_json(path, project)
        conn.execute("""INSERT INTO projects(id,revision,file,created_at,updated_at) VALUES(?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,file=excluded.file,updated_at=excluded.updated_at""",
                     (project["id"], project["revision"], _store_path(path), project["createdAt"], project["updatedAt"]))
        conn.commit()
        return project


def get_project(project_id: str) -> dict:
    with _lock:
        row = _db().execute("SELECT file FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise KeyError("项目不存在")
        return _read_json(_resolve_stored_path(row["file"]))


def list_projects() -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT file FROM projects ORDER BY created_at DESC,id").fetchall()
        return [_read_json(_resolve_stored_path(row["file"])) for row in rows]


def create_job(job: dict) -> None:
    with _lock:
        _db().execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
            job["id"], job["kind"], job["status"], job["progress"], job["stage"],
            job["experimentId"], job["error"], job["inputHash"],
            json.dumps(job["input"], ensure_ascii=False, allow_nan=False), job["createdAt"], job["updatedAt"]))
        _db().commit()


def update_job(job_id: str, **fields) -> dict:
    allowed = {"status", "progress", "stage", "experimentId", "error", "updatedAt"}
    if set(fields) - allowed:
        raise ValueError("unsupported job fields")
    with _lock:
        conn = _db()
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError("任务不存在")
        for key, value in fields.items():
            column = "experiment_id" if key == "experimentId" else "updated_at" if key == "updatedAt" else key
            conn.execute(f"UPDATE jobs SET {column}=? WHERE id=?", (value, job_id))
        conn.commit()
        return get_job(job_id)


def get_job(job_id: str) -> dict:
    with _lock:
        row = _db().execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError("任务不存在")
        return {"id": row["id"], "kind": row["kind"], "status": row["status"],
                "progress": row["progress"], "stage": row["stage"],
                "experimentId": row["experiment_id"], "error": row["error"],
                "inputHash": row["input_hash"], "input": json.loads(row["input_json"]),
                "createdAt": row["created_at"], "updatedAt": row["updated_at"]}


def find_active_job(input_hash: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT id FROM jobs WHERE input_hash=? AND status IN ('queued','running') ORDER BY created_at LIMIT 1", (input_hash,)).fetchone()
        return get_job(row["id"]) if row else None


def commit_experiment(experiment: dict, result: dict, job_id: str) -> None:
    with _lock:
        path = _file_for("experiments", experiment["id"])
        _atomic_json(path, {"experiment": experiment, "result": result})
        conn = _db()
        conn.execute("INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?)", (
            experiment["id"], experiment["kind"], "succeeded", experiment["inputHash"],
            json.dumps(experiment["inputSnapshot"], ensure_ascii=False, allow_nan=False),
            json.dumps(experiment, ensure_ascii=False, allow_nan=False), _store_path(path), experiment["createdAt"]))
        conn.execute("UPDATE jobs SET status='succeeded',progress=1,stage='completed',experiment_id=?,error=NULL,updated_at=? WHERE id=?",
                     (experiment["id"], experiment["createdAt"], job_id))
        conn.commit()


def list_experiments() -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT metadata_json FROM experiments ORDER BY created_at DESC,id").fetchall()
        return [json.loads(row["metadata_json"]) for row in rows]


def list_experiment_summaries(limit: int = 25, cursor: str | None = None,
                              project_id: str | None = None, kind: str | None = None) -> dict:
    """Return one bounded page from a frozen rowid snapshot, without result JSON."""
    validate_limit(limit)
    validate_filters(project_id, kind)
    token = decode_cursor(cursor, project_id=project_id, kind=kind) if cursor is not None else None
    with _lock:
        conn = _db()
        owns_transaction = not conn.in_transaction
        if owns_transaction:
            conn.execute("BEGIN")
        try:
            if token is None:
                snapshot_at = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
                max_row_id = conn.execute("SELECT COALESCE(MAX(rowid),0) FROM experiments").fetchone()[0]
                boundary = None
            else:
                snapshot_at = token["snapshotAt"]
                max_row_id = token["maxRowId"]
                boundary = (token["createdAt"], token["id"])
            clauses = ["rowid <= ?"]
            params: list[Any] = [max_row_id]
            if project_id is not None:
                clauses.append("json_extract(metadata_json,'$.projectId') = ?")
                params.append(project_id)
            if kind is not None:
                clauses.append("kind = ?")
                params.append(kind)
            if boundary is not None:
                clauses.append("(created_at < ? OR (created_at = ? AND id > ?))")
                params.extend((boundary[0], boundary[0], boundary[1]))
            params.append(limit + 1)
            rows = conn.execute(
                "SELECT rowid AS snapshot_rowid,id,created_at,metadata_json FROM experiments WHERE "
                + " AND ".join(clauses)
                + " ORDER BY created_at DESC,id ASC LIMIT ?",
                params,
            ).fetchall()
            visible = rows[:limit]
            items = []
            for row in visible:
                metadata = json.loads(row["metadata_json"])
                if not isinstance(metadata, dict):
                    raise ValueError("experiment metadata must be a JSON object")
                input_snapshot = metadata.get("inputSnapshot")
                project_name = input_snapshot.get("name") if isinstance(input_snapshot, dict) else None
                item = {key: value for key, value in metadata.items()
                        if key not in {"inputSnapshot", "result", "points", "grid"}}
                item["projectName"] = project_name if isinstance(project_name, str) else metadata.get("projectId", "")
                items.append(item)
            next_cursor = None
            if len(rows) > limit:
                last = visible[-1]
                next_cursor = encode_cursor(snapshot_at=snapshot_at, max_row_id=max_row_id,
                                            created_at=last["created_at"], experiment_id=last["id"],
                                            project_id=project_id, kind=kind)
            if owns_transaction:
                conn.commit()
            return {"items": items, "nextCursor": next_cursor, "snapshotAt": snapshot_at}
        except Exception:
            if owns_transaction:
                conn.rollback()
            raise


def get_experiment(experiment_id: str) -> dict:
    with _lock:
        row = _db().execute("SELECT metadata_json FROM experiments WHERE id=?", (experiment_id,)).fetchone()
        if not row:
            raise KeyError("实验不存在")
        return json.loads(row["metadata_json"])


def get_experiment_result(experiment_id: str) -> dict:
    with _lock:
        row = _db().execute("SELECT file FROM experiments WHERE id=?", (experiment_id,)).fetchone()
        if not row:
            raise KeyError("实验不存在")
        try:
            return _read_json(_resolve_stored_path(row["file"]))["result"]
        except (KeyError, TypeError) as exc:
            raise ValueError("实验结果文件不完整") from exc


def _analysis_identity(kind: str, record_id: str) -> None:
    if kind not in {"analysis-group", "calibration"} or not isinstance(record_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", record_id):
        raise ValueError("分析记录类型或ID不合法")


def save_analysis_record(kind: str, record_id: str, record: dict) -> dict:
    """Add an immutable analysis snapshot; existing records are never updated."""
    _analysis_identity(kind, record_id)
    with _lock:
        conn = _db()
        if conn.execute("SELECT id FROM analysis_records WHERE id=?", (record_id,)).fetchone():
            raise ValueError("分析记录ID已存在，不允许覆盖")
        path = _file_for("analysis", record_id)
        if path.exists():
            raise ValueError("分析记录文件已存在，不允许覆盖")
        created = record["createdAt"]
        if kind == "analysis-group":
            summary = {key: record.get(key) for key in ("id", "kind", "createdAt", "analysisVersion", "converged")}
            summary["layerCount"] = len(record.get("layers", []))
        else:
            summary = {key: record.get(key) for key in ("calibrationId", "createdAt", "synthetic", "fieldValidation")}
            summary.update(fittedExponent=record["fit"]["fittedExponent"], rowCount=record["sampleCounts"]["rows"], groupCount=record["sampleCounts"]["groups"])
        _atomic_json(path, record)
        conn.execute("INSERT INTO analysis_records VALUES(?,?,?,?,?)", (record_id, kind, _store_path(path), json.dumps(summary, ensure_ascii=False, allow_nan=False), created))
        conn.commit()
        return record


def get_analysis_record(kind: str, record_id: str) -> dict:
    _analysis_identity(kind, record_id)
    with _lock:
        row = _db().execute("SELECT file FROM analysis_records WHERE id=? AND kind=?", (record_id, kind)).fetchone()
        if not row:
            raise KeyError("分析记录不存在")
        return _read_json(_resolve_stored_path(row["file"]))


def list_analysis_records(kind: str) -> list[dict]:
    _analysis_identity(kind, "list")
    with _lock:
        rows = _db().execute("SELECT metadata_json FROM analysis_records WHERE kind=? ORDER BY created_at DESC,id", (kind,)).fetchall()
        return [json.loads(row[0]) for row in rows]


def close_for_tests() -> None:
    global _conn, _root
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        _root = None


def reset_for_tests() -> None:
    close_for_tests()
    initialize()
