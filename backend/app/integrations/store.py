"""التخزين المحلي لتكاملات الأدوات الخارجية (MCP و REST)."""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..db import get_db


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class StoredIntegration:
    id: str
    name: str
    description: str
    kind: str
    endpoint: str
    auth_type: str
    auth_header: str
    auth_secret: str | None
    headers: dict[str, str] = field(default_factory=dict)
    rest_method: str = "GET"
    tool_name: str = ""
    tool_description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    approval_required: bool = True
    enabled: bool = True
    tools: list[dict[str, Any]] = field(default_factory=list)
    last_status: str = "untested"
    last_error: str = ""
    last_tested_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


def _json_dict(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _json_list(raw: str | None) -> list[dict[str, Any]]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _row_to_integration(row: sqlite3.Row) -> StoredIntegration:
    headers = _json_dict(row["headers"])
    return StoredIntegration(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        kind=row["kind"],
        endpoint=row["endpoint"],
        auth_type=row["auth_type"],
        auth_header=row["auth_header"] or "",
        auth_secret=row["auth_secret"] or None,
        headers={str(key): str(value) for key, value in headers.items()},
        rest_method=row["rest_method"] or "GET",
        tool_name=row["tool_name"] or "",
        tool_description=row["tool_description"] or "",
        input_schema=_json_dict(row["input_schema"]),
        approval_required=bool(row["approval_required"]),
        enabled=bool(row["enabled"]),
        tools=_json_list(row["tools"]),
        last_status=row["last_status"] or "untested",
        last_error=row["last_error"] or "",
        last_tested_at=row["last_tested_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_integrations() -> list[StoredIntegration]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM integrations ORDER BY created_at ASC").fetchall()
    return [_row_to_integration(row) for row in rows]


def get_integration(integration_id: str) -> StoredIntegration | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM integrations WHERE id = ?", (integration_id,)).fetchone()
    return _row_to_integration(row) if row else None


def _normalized_tools(tools: list[dict[str, Any]] | None) -> str:
    return json.dumps(tools or [], ensure_ascii=False)


def create_integration(
    *,
    name: str,
    description: str,
    kind: str,
    endpoint: str,
    auth_type: str,
    auth_header: str,
    auth_secret: str | None,
    headers: dict[str, str],
    rest_method: str,
    tool_name: str,
    tool_description: str,
    input_schema: dict[str, Any],
    approval_required: bool,
    enabled: bool,
    tools: list[dict[str, Any]] | None = None,
    last_status: str = "untested",
    last_error: str = "",
    last_tested_at: str | None = None,
) -> StoredIntegration:
    integration_id = f"int_{uuid.uuid4().hex[:10]}"
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO integrations (
                id, name, description, kind, endpoint, auth_type, auth_header, auth_secret,
                headers, rest_method, tool_name, tool_description, input_schema,
                approval_required, enabled, tools, last_status, last_error, last_tested_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                integration_id,
                name,
                description,
                kind,
                endpoint,
                auth_type,
                auth_header,
                auth_secret,
                json.dumps(headers, ensure_ascii=False),
                rest_method,
                tool_name,
                tool_description,
                json.dumps(input_schema, ensure_ascii=False),
                int(approval_required),
                int(enabled),
                _normalized_tools(tools),
                last_status,
                last_error,
                last_tested_at,
                timestamp,
                timestamp,
            ),
        )
    integration = get_integration(integration_id)
    assert integration is not None
    return integration


def update_integration(
    integration_id: str,
    *,
    name: str,
    description: str,
    endpoint: str,
    auth_type: str,
    auth_header: str,
    auth_secret: str | None,
    headers: dict[str, str],
    rest_method: str,
    tool_name: str,
    tool_description: str,
    input_schema: dict[str, Any],
    approval_required: bool,
    enabled: bool,
    tools: list[dict[str, Any]],
    last_status: str,
    last_error: str,
    last_tested_at: str | None,
) -> StoredIntegration | None:
    if get_integration(integration_id) is None:
        return None
    with get_db() as conn:
        conn.execute(
            """
            UPDATE integrations SET
                name = ?, description = ?, endpoint = ?, auth_type = ?, auth_header = ?,
                auth_secret = ?, headers = ?, rest_method = ?, tool_name = ?,
                tool_description = ?, input_schema = ?, approval_required = ?, enabled = ?,
                tools = ?, last_status = ?, last_error = ?, last_tested_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                name,
                description,
                endpoint,
                auth_type,
                auth_header,
                auth_secret,
                json.dumps(headers, ensure_ascii=False),
                rest_method,
                tool_name,
                tool_description,
                json.dumps(input_schema, ensure_ascii=False),
                int(approval_required),
                int(enabled),
                _normalized_tools(tools),
                last_status,
                last_error,
                last_tested_at,
                now_iso(),
                integration_id,
            ),
        )
    return get_integration(integration_id)


def set_integration_probe(
    integration_id: str,
    *,
    tools: list[dict[str, Any]] | None = None,
    last_status: str,
    last_error: str = "",
) -> StoredIntegration | None:
    existing = get_integration(integration_id)
    if existing is None:
        return None
    return update_integration(
        integration_id,
        name=existing.name,
        description=existing.description,
        endpoint=existing.endpoint,
        auth_type=existing.auth_type,
        auth_header=existing.auth_header,
        auth_secret=existing.auth_secret,
        headers=existing.headers,
        rest_method=existing.rest_method,
        tool_name=existing.tool_name,
        tool_description=existing.tool_description,
        input_schema=existing.input_schema,
        approval_required=existing.approval_required,
        enabled=existing.enabled,
        tools=tools if tools is not None else existing.tools,
        last_status=last_status,
        last_error=last_error,
        last_tested_at=now_iso(),
    )


def delete_integration(integration_id: str) -> StoredIntegration | None:
    existing = get_integration(integration_id)
    if existing is None:
        return None
    with get_db() as conn:
        conn.execute("DELETE FROM integrations WHERE id = ?", (integration_id,))
    return existing


def remove_tools_from_agents(runtime_names: set[str]) -> None:
    """يزيل أسماء أدوات التكامل المحذوف من قوائم أدوات الوكلاء الحاليين."""
    if not runtime_names:
        return
    with get_db() as conn:
        rows = conn.execute("SELECT id, tools FROM agents").fetchall()
        for row in rows:
            try:
                tools = json.loads(row["tools"] or "[]")
            except (TypeError, ValueError):
                continue
            if not isinstance(tools, list):
                continue
            filtered = [name for name in tools if name not in runtime_names]
            if filtered != tools:
                conn.execute(
                    "UPDATE agents SET tools = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(filtered, ensure_ascii=False), now_iso(), row["id"]),
                )
