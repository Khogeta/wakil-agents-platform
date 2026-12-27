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
    oauth_client_id: str = ""
    oauth_client_secret: str | None = None
    oauth_client_source: str = ""
    oauth_access_token: str | None = None
    oauth_refresh_token: str | None = None
    oauth_token_expires_at: str | None = None
    oauth_scope: str = ""
    oauth_token_endpoint: str = ""
    oauth_revocation_endpoint: str = ""
    oauth_resource: str = ""
    oauth_token_endpoint_auth_method: str = "none"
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
        oauth_client_id=row["oauth_client_id"] or "",
        oauth_client_secret=row["oauth_client_secret"] or None,
        oauth_client_source=row["oauth_client_source"] or "",
        oauth_access_token=row["oauth_access_token"] or None,
        oauth_refresh_token=row["oauth_refresh_token"] or None,
        oauth_token_expires_at=row["oauth_token_expires_at"],
        oauth_scope=row["oauth_scope"] or "",
        oauth_token_endpoint=row["oauth_token_endpoint"] or "",
        oauth_revocation_endpoint=row["oauth_revocation_endpoint"] or "",
        oauth_resource=row["oauth_resource"] or "",
        oauth_token_endpoint_auth_method=row["oauth_token_endpoint_auth_method"] or "none",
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


_OAUTH_COLUMN_NAMES = frozenset(
    {
        "oauth_client_id",
        "oauth_client_secret",
        "oauth_client_source",
        "oauth_access_token",
        "oauth_refresh_token",
        "oauth_token_expires_at",
        "oauth_scope",
        "oauth_token_endpoint",
        "oauth_revocation_endpoint",
        "oauth_resource",
        "oauth_token_endpoint_auth_method",
    }
)


def update_integration_oauth(integration_id: str, **fields: Any) -> StoredIntegration | None:
    """يحدّث حقول OAuth فقط دون المساس بإعدادات التكامل الأخرى.

    القيم المسموحة هي أعمدة oauth_* المعروفة فقط؛ تُمرَّر None لمسح قيمة نصية.
    """
    updates = {key: value for key, value in fields.items() if key in _OAUTH_COLUMN_NAMES}
    if not updates:
        return get_integration(integration_id)
    if get_integration(integration_id) is None:
        return None
    assignments = ", ".join(f"{column} = ?" for column in updates)
    values = list(updates.values())
    with get_db() as conn:
        conn.execute(
            f"UPDATE integrations SET {assignments}, updated_at = ? WHERE id = ?",
            (*values, now_iso(), integration_id),
        )
    return get_integration(integration_id)


def clear_oauth_tokens(
    integration_id: str,
    *,
    last_status: str | None = None,
    last_error: str | None = None,
    enabled: bool | None = None,
) -> StoredIntegration | None:
    """يمسح رموز OAuth مع الإبقاء على بيانات العميل المسجّل وإعدادات التكامل."""
    updated = update_integration_oauth(
        integration_id,
        oauth_access_token=None,
        oauth_refresh_token=None,
        oauth_token_expires_at=None,
        oauth_scope="",
    )
    if updated is None:
        return None
    if last_status is not None or last_error is not None or enabled is not None:
        with get_db() as conn:
            assignments: list[str] = []
            values: list[Any] = []
            if last_status is not None:
                assignments.append("last_status = ?")
                values.append(last_status)
            if last_error is not None:
                assignments.append("last_error = ?")
                values.append(last_error)
            if enabled is not None:
                assignments.append("enabled = ?")
                values.append(1 if enabled else 0)
            conn.execute(
                f"UPDATE integrations SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
                (*values, now_iso(), integration_id),
            )
    return get_integration(integration_id)


def save_oauth_connection(
    integration_id: str,
    *,
    client_id: str,
    client_secret: str | None,
    client_source: str,
    token_endpoint_auth_method: str,
    access_token: str,
    refresh_token: str | None,
    expires_at: str | None,
    scope: str,
    token_endpoint: str,
    revocation_endpoint: str,
    resource: str,
) -> StoredIntegration | None:
    """يحفظ نتيجة ربط OAuth كاملة ويُفعّل التكامل ويصفّر حالة الفحص."""
    if get_integration(integration_id) is None:
        return None
    with get_db() as conn:
        conn.execute(
            """
            UPDATE integrations SET
                oauth_client_id = ?, oauth_client_secret = ?, oauth_client_source = ?,
                oauth_token_endpoint_auth_method = ?, oauth_access_token = ?,
                oauth_refresh_token = ?, oauth_token_expires_at = ?, oauth_scope = ?,
                oauth_token_endpoint = ?, oauth_revocation_endpoint = ?, oauth_resource = ?,
                enabled = 1, last_status = 'untested', last_error = '', updated_at = ?
            WHERE id = ?
            """,
            (
                client_id,
                client_secret,
                client_source,
                token_endpoint_auth_method,
                access_token,
                refresh_token,
                expires_at,
                scope,
                token_endpoint,
                revocation_endpoint,
                resource,
                now_iso(),
                integration_id,
            ),
        )
    return get_integration(integration_id)


def clear_oauth_configuration(
    integration_id: str,
    *,
    last_status: str | None = None,
    last_error: str | None = None,
) -> StoredIntegration | None:
    """يمسح كل بيانات OAuth (العميل والرموز) عند تغيير نوع المصادقة أو العنوان."""
    if get_integration(integration_id) is None:
        return None
    with get_db() as conn:
        assignments = [
            "oauth_client_id = ''",
            "oauth_client_secret = NULL",
            "oauth_client_source = ''",
            "oauth_access_token = NULL",
            "oauth_refresh_token = NULL",
            "oauth_token_expires_at = NULL",
            "oauth_scope = ''",
            "oauth_token_endpoint = ''",
            "oauth_revocation_endpoint = ''",
            "oauth_resource = ''",
            "oauth_token_endpoint_auth_method = 'none'",
        ]
        values: list[Any] = []
        if last_status is not None:
            assignments.append("last_status = ?")
            values.append(last_status)
        if last_error is not None:
            assignments.append("last_error = ?")
            values.append(last_error)
        assignments.append("updated_at = ?")
        values.append(now_iso())
        values.append(integration_id)
        conn.execute(
            f"UPDATE integrations SET {', '.join(assignments)} WHERE id = ?",
            tuple(values),
        )
    return get_integration(integration_id)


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
