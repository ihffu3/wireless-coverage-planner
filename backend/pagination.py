"""Strict, structured cursors for stable local experiment-summary pagination."""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime
from typing import Any


_CURSOR_FIELDS = {"version", "snapshotAt", "maxRowId", "createdAt", "id", "projectId", "kind"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_TOKEN_CHARS = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_limit(limit: Any) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 through 100")
    return limit


def validate_filters(project_id: Any, kind: Any) -> None:
    if project_id is not None and (not isinstance(project_id, str) or not _SAFE_ID.fullmatch(project_id)):
        raise ValueError("projectId filter is invalid")
    if kind is not None and (not isinstance(kind, str) or kind not in {"simulation", "optimization"}):
        raise ValueError("kind filter is invalid")


def _timestamp(value: Any, label: str) -> bool:
    if not isinstance(value, str) or not value or len(value) > 80:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def encode_cursor(*, snapshot_at: str, max_row_id: int, created_at: str, experiment_id: str,
                  project_id: str | None, kind: str | None) -> str:
    payload = {
        "version": 1,
        "snapshotAt": snapshot_at,
        "maxRowId": max_row_id,
        "createdAt": created_at,
        "id": experiment_id,
        "projectId": project_id,
        "kind": kind,
    }
    _validate_payload(payload)
    raw = json.dumps(payload, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: Any, *, project_id: str | None, kind: str | None) -> dict[str, Any]:
    if not isinstance(cursor, str) or not cursor or len(cursor.encode("utf-8", errors="ignore")) > 4096:
        raise ValueError("cursor must be a base64url token of at most 4096 bytes")
    if not _TOKEN_CHARS.fullmatch(cursor) or len(cursor) % 4 == 1:
        raise ValueError("cursor encoding is invalid")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        payload = json.loads(raw.decode("ascii"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError, binascii.Error) as exc:
        raise ValueError("cursor encoding is invalid") from exc
    if not isinstance(payload, dict) or set(payload) != _CURSOR_FIELDS:
        raise ValueError("cursor structure is invalid")
    _validate_payload(payload)
    if payload["projectId"] != project_id or payload["kind"] != kind:
        raise ValueError("cursor filters do not match this request")
    # Reject alternate encodings and noncanonical JSON tokens to make evidence
    # and cursor comparisons deterministic.
    if encode_cursor(snapshot_at=payload["snapshotAt"], max_row_id=payload["maxRowId"],
                     created_at=payload["createdAt"], experiment_id=payload["id"],
                     project_id=payload["projectId"], kind=payload["kind"]) != cursor:
        raise ValueError("cursor encoding is not canonical")
    return payload


def _validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != _CURSOR_FIELDS:
        raise ValueError("cursor structure is invalid")
    version = payload["version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise ValueError("cursor version is invalid")
    if not _timestamp(payload["snapshotAt"], "snapshotAt") or not _timestamp(payload["createdAt"], "createdAt"):
        raise ValueError("cursor timestamps are invalid")
    row_id = payload["maxRowId"]
    if isinstance(row_id, bool) or not isinstance(row_id, int) or not 0 <= row_id <= 2**63 - 1:
        raise ValueError("cursor row snapshot is invalid")
    if not isinstance(payload["id"], str) or not _SAFE_ID.fullmatch(payload["id"]):
        raise ValueError("cursor sort boundary is invalid")
    project_id, kind = payload["projectId"], payload["kind"]
    validate_filters(project_id, kind)
