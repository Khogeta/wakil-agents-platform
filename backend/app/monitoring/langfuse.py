"""تكامل Langfuse: إعدادات الاتصال، اختبار الاتصال، وتصدير آثار التنفيذ."""
from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from ..config import get_settings
from ..db import get_db
from ..repositories import get_run, now_iso
from ..schemas import (
    LangfuseExportOut,
    LangfuseSettingsIn,
    LangfuseSettingsOut,
    LangfuseTestOut,
    RunOut,
)

DEFAULT_HOST = "https://cloud.langfuse.com"
_REQUEST_TIMEOUT = httpx.Timeout(15.0, connect=8.0)
_TEST_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class LangfuseError(Exception):
    """خطأ في إعدادات Langfuse أو في الاتصال بخدمته."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class LangfuseConfig:
    enabled: bool
    host: str
    public_key: str
    secret_key: str
    saved_in_app: bool
    source: str

    @property
    def configured(self) -> bool:
        return bool(self.public_key and self.secret_key)


def _mask_secret(secret: str) -> str:
    value = (secret or "").strip()
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return f"••••{value[-4:]}"


def _normalize_host(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        value = DEFAULT_HOST
    if any(char.isspace() or ord(char) < 32 for char in value):
        raise LangfuseError("عنوان خادم Langfuse غير صالح. أدخل عنواناً مثل https://cloud.langfuse.com.", 422)
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise LangfuseError("رقم المنفذ في عنوان Langfuse غير صالح.", 422) from exc
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or port == 0
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise LangfuseError(
            "عنوان خادم Langfuse يجب أن يبدأ بـ http:// أو https:// دون بيانات دخول أو معاملات استعلام.",
            422,
        )
    path = parsed.path.rstrip("/")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _get_settings_row():
    try:
        with get_db() as conn:
            return conn.execute("SELECT * FROM langfuse_settings WHERE id = 1").fetchone()
    except sqlite3.OperationalError:
        return None


def get_langfuse_config() -> LangfuseConfig:
    settings = get_settings()
    env_public = (settings.langfuse_public_key or "").strip()
    env_secret = (settings.langfuse_secret_key or "").strip()
    try:
        env_host = _normalize_host(settings.langfuse_host)
    except LangfuseError:
        env_host = DEFAULT_HOST
    row = _get_settings_row()
    if row is not None:
        stored_public = (row["public_key"] or "").strip()
        stored_secret = (row["secret_key"] or "").strip()
        public_key = stored_public or env_public
        secret_key = stored_secret or env_secret
        try:
            host = _normalize_host(row["host"] or settings.langfuse_host)
        except LangfuseError:
            host = env_host
        if stored_public or stored_secret:
            source = "app"
        elif public_key and secret_key:
            source = "env"
        else:
            source = "none"
        return LangfuseConfig(
            enabled=bool(row["enabled"]),
            host=host,
            public_key=public_key,
            secret_key=secret_key,
            saved_in_app=True,
            source=source,
        )
    return LangfuseConfig(
        enabled=bool(settings.langfuse_enabled),
        host=env_host,
        public_key=env_public,
        secret_key=env_secret,
        saved_in_app=False,
        source="env" if (env_public and env_secret) else "none",
    )


def get_langfuse_settings() -> LangfuseSettingsOut:
    config = get_langfuse_config()
    with get_db() as conn:
        exported_count = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM langfuse_exports WHERE status = 'exported'"
            ).fetchone()["c"]
        )
        failed_count = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM langfuse_exports WHERE status = 'failed'"
            ).fetchone()["c"]
        )
        last_row = conn.execute(
            "SELECT MAX(exported_at) AS last_at FROM langfuse_exports WHERE status = 'exported'"
        ).fetchone()
        pending_count = int(
            conn.execute(
                """
                SELECT COUNT(*) AS c FROM runs r
                LEFT JOIN langfuse_exports e ON e.run_id = r.id
                WHERE r.status IN ('completed', 'failed')
                  AND (e.run_id IS NULL OR e.status != 'exported')
                """
            ).fetchone()["c"]
        )
    return LangfuseSettingsOut(
        enabled=config.enabled,
        configured=config.configured,
        host=config.host,
        public_key=config.public_key,
        has_secret_key=bool(config.secret_key),
        secret_key_masked=_mask_secret(config.secret_key),
        saved_in_app=config.saved_in_app,
        source=config.source,  # type: ignore[arg-type]
        exported_count=exported_count,
        failed_count=failed_count,
        pending_export_count=pending_count,
        last_export_at=last_row["last_at"] if last_row else None,
    )


def save_langfuse_settings(payload: LangfuseSettingsIn) -> LangfuseSettingsOut:
    settings = get_settings()
    host = _normalize_host(payload.host)
    public_key = (payload.public_key or "").strip()
    if any(char.isspace() or ord(char) < 32 for char in public_key):
        raise LangfuseError("مفتاح Langfuse العام (Public Key) غير صالح: لا يجب أن يحتوي على مسافات.", 422)
    secret_input = (payload.secret_key or "").strip()
    if any(char.isspace() or ord(char) < 32 for char in secret_input):
        raise LangfuseError("مفتاح Langfuse السري (Secret Key) غير صالح: لا يجب أن يحتوي على مسافات.", 422)

    existing = _get_settings_row()
    existing_secret = (existing["secret_key"] or "").strip() if existing else ""
    stored_secret = secret_input or existing_secret
    env_public = (settings.langfuse_public_key or "").strip()
    env_secret = (settings.langfuse_secret_key or "").strip()
    effective_public = public_key or env_public
    effective_secret = stored_secret or env_secret
    if payload.enabled and not (effective_public and effective_secret):
        raise LangfuseError(
            "لا يمكن تفعيل تكامل Langfuse قبل إدخال Public Key وSecret Key.", 422
        )
    if public_key and len(public_key) < 4:
        raise LangfuseError("مفتاح Langfuse العام (Public Key) قصير جداً.", 422)
    if secret_input and len(secret_input) < 4:
        raise LangfuseError("مفتاح Langfuse السري (Secret Key) قصير جداً.", 422)

    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO langfuse_settings (id, enabled, host, public_key, secret_key, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                enabled = excluded.enabled,
                host = excluded.host,
                public_key = excluded.public_key,
                secret_key = excluded.secret_key,
                updated_at = excluded.updated_at
            """,
            (
                int(payload.enabled),
                host,
                public_key,
                stored_secret or None,
                timestamp,
            ),
        )
    return get_langfuse_settings()


def delete_langfuse_settings() -> LangfuseSettingsOut:
    with get_db() as conn:
        conn.execute("DELETE FROM langfuse_settings WHERE id = 1")
    return get_langfuse_settings()


# ------------------------------ بناء أحداث Langfuse ------------------------------


def _compact_mapping(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


def build_langfuse_batch(run: RunOut) -> list[dict[str, Any]]:
    """يبني دفعة أحداث Langfuse لتنفيذ واحد: أثر + استدعاءات نموذج + خطوات أدوات + تقييم."""
    trace_id = f"wakil-run-{run.id}"
    timestamp = now_iso()
    base_time = run.created_at or timestamp
    metadata: dict[str, Any] = {
        "run_id": run.id,
        "agent_id": run.agent_id,
        "agent_name": run.agent_name,
        "provider": run.provider,
        "model": run.model,
        "status": run.status,
        "llm_calls": run.llm_calls,
        "tool_calls": run.tool_calls,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "total_tokens": run.input_tokens + run.output_tokens,
        "cost_usd": run.cost_usd,
        "duration_ms": run.duration_ms,
        "output_truncated": run.output_truncated,
    }
    if run.feedback is not None:
        metadata["feedback_rating"] = run.feedback.rating
    trace_body = _compact_mapping(
        {
            "id": trace_id,
            "name": "wakil.run",
            "timestamp": base_time,
            "input": {"task": run.task},
            "output": run.final_output or run.error or "",
            "metadata": metadata,
            "tags": ["wakil", f"provider:{run.provider}", f"status:{run.status}"],
        }
    )
    batch: list[dict[str, Any]] = [
        {
            "id": str(uuid.uuid4()),
            "type": "trace-create",
            "timestamp": timestamp,
            "body": trace_body,
        }
    ]

    for index, step in enumerate(run.steps or []):
        if not isinstance(step, dict):
            continue
        step_type = step.get("type")
        meta = step.get("meta") if isinstance(step.get("meta"), dict) else {}
        title = str(step.get("title") or step.get("tool") or "خطوة")
        status = str(step.get("status") or "info")
        level = "ERROR" if status == "error" else "DEFAULT"
        if step_type == "llm":
            input_tokens = int(meta.get("input_tokens") or 0)
            output_tokens = int(meta.get("output_tokens") or 0)
            llm_metadata = {
                key: meta.get(key)
                for key in (
                    "model",
                    "model_call",
                    "input_tokens",
                    "output_tokens",
                    "cost_usd",
                    "max_output_tokens",
                    "finish_reason",
                    "truncated",
                    "output_cap_adjusted",
                    "skills",
                    "skills_skipped",
                    "tools_offered",
                )
                if key in meta
            }
            llm_metadata["status"] = status
            body = _compact_mapping(
                {
                    "id": f"{trace_id}-generation-{index}",
                    "traceId": trace_id,
                    "name": title,
                    "startTime": base_time,
                    "endTime": base_time,
                    "model": str(meta.get("model") or run.model),
                    "output": str(step.get("detail") or ""),
                    "usage": {
                        "input": input_tokens,
                        "output": output_tokens,
                        "total": input_tokens + output_tokens,
                        "unit": "TOKENS",
                    },
                    "metadata": llm_metadata,
                    "level": level,
                    "statusMessage": step.get("detail") if status == "error" else None,
                }
            )
            batch.append(
                {
                    "id": str(uuid.uuid4()),
                    "type": "generation-create",
                    "timestamp": timestamp,
                    "body": body,
                }
            )
        elif step_type in ("tool", "approval", "error"):
            span_metadata = {"step_type": step_type, "status": status, **meta}
            if step.get("tool"):
                span_metadata["tool"] = step.get("tool")
            body = _compact_mapping(
                {
                    "id": f"{trace_id}-span-{index}",
                    "traceId": trace_id,
                    "name": title,
                    "startTime": base_time,
                    "endTime": base_time,
                    "input": step.get("input"),
                    "output": step.get("output_preview") or step.get("detail"),
                    "metadata": span_metadata,
                    "level": level,
                    "statusMessage": step.get("detail") if status == "error" else None,
                }
            )
            batch.append(
                {
                    "id": str(uuid.uuid4()),
                    "type": "span-create",
                    "timestamp": timestamp,
                    "body": body,
                }
            )

    if run.feedback is not None:
        score_body = _compact_mapping(
            {
                "id": f"{trace_id}-feedback",
                "traceId": trace_id,
                "name": "user_feedback",
                "value": 1 if run.feedback.rating == 1 else 0,
                "comment": run.feedback.note or None,
                "dataType": "NUMERIC",
            }
        )
        batch.append(
            {
                "id": str(uuid.uuid4()),
                "type": "score-create",
                "timestamp": timestamp,
                "body": score_body,
            }
        )
    return batch


# ------------------------------ الاتصال والتصدير ------------------------------


def _http_error_message(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "انتهت مهلة الاتصال بخدمة Langfuse. تحقّق من العنوان والاتصال بالشبكة."
    return "تعذّر الاتصال بخدمة Langfuse. تحقّق من العنوان والاتصال بالشبكة."


def _status_message(status_code: int, service: str = "Langfuse") -> str:
    if status_code in (401, 403):
        return f"رفضت خدمة {service} بيانات الاعتماد. تحقّق من Public Key وSecret Key."
    if status_code == 404:
        return f"تعذّر العثور على خدمة {service} على العنوان المحدد. تحقّق من Host."
    return f"فشل الاتصال بخدمة {service} (رمز {status_code})."


async def test_langfuse_connection() -> LangfuseTestOut:
    config = get_langfuse_config()
    if not config.configured:
        return LangfuseTestOut(
            ok=False,
            message="أدخل Public Key وSecret Key في إعدادات Langfuse أولاً.",
        )
    started = time.perf_counter()
    url = f"{config.host}/api/public/projects"
    try:
        async with httpx.AsyncClient(timeout=_TEST_TIMEOUT) as client:
            response = await client.get(url, auth=(config.public_key, config.secret_key))
    except httpx.HTTPError as exc:
        return LangfuseTestOut(ok=False, message=_http_error_message(exc))
    latency_ms = int((time.perf_counter() - started) * 1000)
    if not (200 <= response.status_code < 300):
        return LangfuseTestOut(
            ok=False,
            message=_status_message(response.status_code),
            latency_ms=latency_ms,
        )
    return LangfuseTestOut(
        ok=True,
        message="تم الاتصال بـ Langfuse بنجاح.",
        latency_ms=latency_ms,
    )


async def _post_ingestion(
    client: httpx.AsyncClient, config: LangfuseConfig, batch: list[dict[str, Any]]
) -> None:
    url = f"{config.host}/api/public/ingestion"
    try:
        response = await client.post(
            url,
            json={"batch": batch},
            auth=(config.public_key, config.secret_key),
        )
    except httpx.HTTPError as exc:
        raise LangfuseError(_http_error_message(exc), 502) from exc
    if response.status_code == 207:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        errors = payload.get("errors") if isinstance(payload, dict) else None
        if errors:
            first = errors[0] if isinstance(errors, list) and errors else errors
            if isinstance(first, dict):
                detail = str(first.get("message") or first.get("error") or "")[:180]
            else:
                detail = str(first)[:180]
            suffix = f": {detail}" if detail else ""
            raise LangfuseError(f"رفضت Langfuse بعض أحداث التتبع{suffix}", 502)
        return
    if not (200 <= response.status_code < 300):
        raise LangfuseError(_status_message(response.status_code), 502)


def _record_export(run_id: int, trace_id: str, status: str, error: str = "") -> None:
    timestamp = now_iso()
    exported_at = timestamp if status == "exported" else None
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO langfuse_exports (run_id, trace_id, status, error, exported_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                trace_id = excluded.trace_id,
                status = excluded.status,
                error = excluded.error,
                exported_at = COALESCE(excluded.exported_at, langfuse_exports.exported_at),
                updated_at = excluded.updated_at
            """,
            (run_id, trace_id, status, (error or "")[:500], exported_at, timestamp),
        )


def _get_export_row(run_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM langfuse_exports WHERE run_id = ?", (run_id,)
        ).fetchone()


async def _export_with_client(
    client: httpx.AsyncClient, config: LangfuseConfig, run: RunOut
) -> None:
    trace_id = f"wakil-run-{run.id}"
    batch = build_langfuse_batch(run)
    try:
        await _post_ingestion(client, config, batch)
    except LangfuseError as exc:
        _record_export(run.id, trace_id, "failed", exc.message)
        raise
    _record_export(run.id, trace_id, "exported", "")


async def export_run_to_langfuse(run: RunOut, config: LangfuseConfig | None = None) -> None:
    cfg = config or get_langfuse_config()
    if not cfg.configured:
        raise LangfuseError("إعدادات Langfuse غير مكتملة: أدخل Public Key وSecret Key أولاً.")
    async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT) as client:
        await _export_with_client(client, cfg, run)


async def maybe_auto_export_run(run: RunOut) -> bool:
    """يصدّر التنفيذ تلقائياً إلى Langfuse عند تفعيل التكامل، دون إفشال المهمة عند الخطأ."""
    if run.status not in ("completed", "failed"):
        return False
    config = get_langfuse_config()
    if not (config.enabled and config.configured):
        return False
    existing = _get_export_row(run.id)
    if existing is not None and existing["status"] == "exported":
        return False
    try:
        await export_run_to_langfuse(run, config)
        return True
    except LangfuseError:
        return False


def _pending_export_ids(limit: int) -> list[int]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT r.id FROM runs r
            LEFT JOIN langfuse_exports e ON e.run_id = r.id
            WHERE r.status IN ('completed', 'failed')
              AND (e.run_id IS NULL OR e.status != 'exported')
            ORDER BY r.id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [int(row["id"]) for row in rows]


async def export_pending_runs(limit: int = 50) -> LangfuseExportOut:
    config = get_langfuse_config()
    if not config.configured:
        raise LangfuseError("إعدادات Langfuse غير مكتملة: أدخل Public Key وSecret Key أولاً.")
    safe_limit = max(1, min(int(limit or 50), 200))
    ids = _pending_export_ids(safe_limit)
    result = LangfuseExportOut(attempted=len(ids))
    if not ids:
        result.message = "لا توجد تنفيذات بحاجة إلى تصدير إلى Langfuse."
        return result
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT) as client:
        for run_id in ids:
            run = get_run(run_id)
            if run is None:
                continue
            try:
                await _export_with_client(client, config, run)
                result.exported += 1
            except LangfuseError as exc:
                result.failed += 1
                if len(errors) < 5:
                    errors.append(f"التنفيذ #{run.id}: {exc.message}")
    result.errors = errors
    if result.failed == 0:
        result.message = f"تم تصدير {result.exported} تنفيذ إلى Langfuse."
    elif result.exported == 0:
        result.message = f"تعذّر تصدير {result.failed} تنفيذ إلى Langfuse."
    else:
        result.message = (
            f"تم تصدير {result.exported} تنفيذ، وتعذّر تصدير {result.failed} تنفيذ إلى Langfuse."
        )
    return result


__all__ = [
    "LangfuseConfig",
    "LangfuseError",
    "build_langfuse_batch",
    "delete_langfuse_settings",
    "export_pending_runs",
    "export_run_to_langfuse",
    "get_langfuse_config",
    "get_langfuse_settings",
    "maybe_auto_export_run",
    "save_langfuse_settings",
    "test_langfuse_connection",
]
