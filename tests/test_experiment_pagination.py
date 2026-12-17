"""M7 storage-level experiment summary snapshot pagination tests."""
import base64
import hashlib
import json
import sqlite3

import pytest


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    from backend import storage

    storage.close_for_tests()
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    storage.initialize()
    yield storage, tmp_path
    storage.close_for_tests()


def _metadata(index, *, created_at="2026-01-01T00:00:00Z", project_id="project-a", kind="simulation"):
    return {
        "id": f"experiment-{index:04d}",
        "kind": kind,
        "status": "succeeded",
        "inputHash": f"hash-{index}",
        "commonInputHash": f"common-{index}",
        "projectId": project_id,
        "inputSnapshot": {"id": project_id, "name": f"工程 {project_id}", "scene": {"large": "x" * 4096}},
        "seed": index,
        "softwareVersion": "1.0.0",
        "modelVersion": "engineering-v1",
        "createdAt": created_at,
        "summary": {"coverageRatio": index / 1000, "validPointCount": 4},
        "baselineId": None,
        "optimizationSettings": None,
        "result": {"points": [{"x": index}]},
        "points": [{"expensive": "point result"}],
    }


def _insert_metadata(storage, metadata, *, rowid=None, stored_result=None):
    conn = storage._db()
    file_path = storage._file_for("experiments", metadata["id"])
    storage._atomic_json(file_path, {"experiment": metadata, "result": stored_result or {"points": [metadata["id"]]}})
    values = (
        metadata["id"], metadata["kind"], metadata["status"], metadata["inputHash"],
        json.dumps(metadata["inputSnapshot"], ensure_ascii=False), json.dumps(metadata, ensure_ascii=False),
        storage._store_path(file_path), metadata["createdAt"],
    )
    if rowid is None:
        conn.execute("INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?)", values)
    else:
        conn.execute("INSERT INTO experiments(rowid,id,kind,status,input_hash,input_json,metadata_json,file,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (rowid, *values))
    conn.commit()


def test_large_metadata_pages_are_stable_ordered_and_allow_limit_changes(isolated_storage):
    storage, _ = isolated_storage
    expected = [_metadata(index) for index in range(1000)]
    with storage._lock:
        for item in expected:
            _insert_metadata(storage, item)

    first = storage.list_experiment_summaries(limit=25)
    assert len(first["items"]) == 25
    assert first["snapshotAt"]
    assert first["nextCursor"]
    assert [item["id"] for item in first["items"]] == [item["id"] for item in expected[:25]]
    assert all("inputSnapshot" not in item and "result" not in item and "points" not in item for item in first["items"])
    assert first["items"][0]["projectName"] == "工程 project-a"

    second = storage.list_experiment_summaries(limit=3, cursor=first["nextCursor"])
    assert [item["id"] for item in second["items"]] == [item["id"] for item in expected[25:28]]
    assert second["snapshotAt"] == first["snapshotAt"]
    final = storage.list_experiment_summaries(limit=100, cursor=second["nextCursor"])
    assert final["snapshotAt"] == first["snapshotAt"]
    assert len(final["items"]) == 100
    assert [item["id"] for item in final["items"]] == [item["id"] for item in expected[28:128]]


def test_filters_are_applied_and_bound_to_cursor_and_empty_result_is_well_formed(isolated_storage):
    storage, _ = isolated_storage
    with storage._lock:
        for i in range(9):
            _insert_metadata(storage, _metadata(i, project_id="p1" if i % 2 else "p2",
                                                kind="simulation" if i < 5 else "optimization"))
    page = storage.list_experiment_summaries(limit=1, project_id="p1", kind="simulation")
    assert all(item["projectId"] == "p1" and item["kind"] == "simulation" for item in page["items"])
    assert page["nextCursor"]
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(limit=2, project_id="p2", kind="simulation", cursor=page["nextCursor"])
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(limit=2, project_id="p1", kind="optimization", cursor=page["nextCursor"])
    empty = storage.list_experiment_summaries(limit=25, project_id="absent")
    assert empty["items"] == [] and empty["nextCursor"] is None and empty["snapshotAt"]


def test_snapshot_rowid_excludes_equal_time_and_backfilled_inserts_and_cursor_survives_page_size_change(isolated_storage):
    storage, _ = isolated_storage
    originals = [_metadata(index) for index in range(80)]
    with storage._lock:
        for item in originals:
            _insert_metadata(storage, item)
    first = storage.list_experiment_summaries(limit=10)
    with storage._lock:
        _insert_metadata(storage, _metadata(9000, created_at="2026-01-01T00:00:00Z"))
        _insert_metadata(storage, _metadata(9001, created_at="2025-01-01T00:00:00Z"))
    seen = [item["id"] for item in first["items"]]
    cursor = first["nextCursor"]
    while cursor:
        page = storage.list_experiment_summaries(limit=17, cursor=cursor)
        assert page["snapshotAt"] == first["snapshotAt"]
        seen.extend(item["id"] for item in page["items"])
        cursor = page["nextCursor"]
    assert seen == [item["id"] for item in originals]


@pytest.mark.parametrize("limit", [True, False, 0, -1, 101, 1.5, "25", None])
def test_limit_requires_strict_integer_inside_contract_bounds(isolated_storage, limit):
    storage, _ = isolated_storage
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(limit=limit)


@pytest.mark.parametrize("cursor", [True, 1, {}, "!", "x" * 4097, "eyJ2ZXJzaW9uIjoxfQ=="])
def test_cursor_rejects_invalid_types_encoding_and_oversize_input(isolated_storage, cursor):
    storage, _ = isolated_storage
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(cursor=cursor)


def test_cursor_payload_types_and_sort_boundary_are_strict(isolated_storage):
    storage, _ = isolated_storage
    with storage._lock:
        _insert_metadata(storage, _metadata(1))
        _insert_metadata(storage, _metadata(2))
    page = storage.list_experiment_summaries(limit=1)
    raw = json.loads(base64.urlsafe_b64decode(page["nextCursor"] + "=="))
    raw["maxRowId"] = True
    bad = base64.urlsafe_b64encode(json.dumps(raw).encode()).decode().rstrip("=")
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(cursor=bad)
    raw["maxRowId"] = 2
    raw["createdAt"] = 2
    bad = base64.urlsafe_b64encode(json.dumps(raw).encode()).decode().rstrip("=")
    with pytest.raises(ValueError):
        storage.list_experiment_summaries(cursor=bad)


def test_limit_filter_types_and_unknown_kind_are_rejected(isolated_storage):
    storage, _ = isolated_storage
    for kwargs in ({"project_id": True}, {"project_id": ""}, {"kind": True}, {"kind": "all"}):
        with pytest.raises(ValueError):
            storage.list_experiment_summaries(**kwargs)


def test_old_full_metadata_and_result_detail_remain_unchanged(isolated_storage):
    storage, _ = isolated_storage
    metadata = _metadata(4)
    result = {"grid": {"columns": 1, "rows": 1}, "points": [{"real": True}]}
    with storage._lock:
        _insert_metadata(storage, metadata, stored_result=result)
    assert storage.get_experiment(metadata["id"]) == metadata
    assert storage.get_experiment_result(metadata["id"]) == result
    assert storage.list_experiments() == [metadata]
    summary = storage.list_experiment_summaries()["items"][0]
    assert summary["id"] == metadata["id"] and "inputSnapshot" not in summary


def _write_legacy_migration_database(root, *, include_analysis=True):
    (root / "projects").mkdir(parents=True)
    (root / "experiments").mkdir(parents=True)
    (root / "analysis").mkdir(parents=True)
    (root / "projects" / "p.json").write_text('{"project":"legacy"}', encoding="utf-8")
    (root / "experiments" / "e.json").write_text('{"experiment":"legacy"}', encoding="utf-8")
    if include_analysis:
        (root / "analysis" / "a.json").write_text('{"analysis":"legacy"}', encoding="utf-8")
    with sqlite3.connect(root / "wireless.sqlite3") as conn:
        conn.execute("CREATE TABLE projects(id TEXT PRIMARY KEY,revision INTEGER NOT NULL,file TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO projects VALUES('p',0,'projects/p.json','2026','2026')")
        conn.execute("CREATE TABLE experiments(id TEXT PRIMARY KEY,kind TEXT NOT NULL,status TEXT NOT NULL,input_hash TEXT NOT NULL,input_json TEXT NOT NULL,metadata_json TEXT NOT NULL,file TEXT NOT NULL,created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO experiments VALUES('e','simulation','succeeded','h','{}','{}','experiments/e.json','2026')")
        conn.execute("CREATE TABLE analysis_records(id TEXT PRIMARY KEY,kind TEXT NOT NULL,file TEXT NOT NULL,metadata_json TEXT NOT NULL,created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO analysis_records VALUES('a','analysis-group','analysis/a.json','{}','2026')")


def test_index_migration_backs_up_database_and_every_referenced_json_including_analysis(tmp_path, monkeypatch):
    from backend import storage

    storage.close_for_tests()
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    _write_legacy_migration_database(tmp_path)
    storage.initialize()
    backup = next((tmp_path / "migration-backups").glob("pre-pagination-*"))
    manifest = json.loads((backup / "backup-manifest.json").read_text(encoding="utf-8"))
    expected = {"wireless.sqlite3", "projects/p.json", "experiments/e.json", "analysis/a.json"}
    assert {item["path"] for item in manifest["files"]} == expected
    for item in manifest["files"]:
        assert hashlib.sha256((backup / item["path"]).read_bytes()).hexdigest() == item["sha256"]
    with sqlite3.connect(backup / "wireless.sqlite3") as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='experiments_created_id'").fetchone()
    with sqlite3.connect(tmp_path / "wireless.sqlite3") as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='experiments_created_id'").fetchone()
    storage.close_for_tests()


def test_backup_failure_keeps_index_migration_closed_on_repeated_startup(tmp_path, monkeypatch):
    from backend import storage

    storage.close_for_tests()
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    _write_legacy_migration_database(tmp_path, include_analysis=False)
    with pytest.raises(FileNotFoundError):
        storage.initialize()
    assert storage._conn is None
    with sqlite3.connect(tmp_path / "wireless.sqlite3") as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='experiments_created_id'").fetchone()
    with pytest.raises(FileNotFoundError):
        storage.initialize()
    assert storage._conn is None
    with sqlite3.connect(tmp_path / "wireless.sqlite3") as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='experiments_created_id'").fetchone()
