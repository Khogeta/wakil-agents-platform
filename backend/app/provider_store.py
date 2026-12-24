"""تخزين إعدادات اتصال المزوّدين التي يدخلها المستخدم من داخل التطبيق."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .db import get_db


@dataclass(frozen=True)
class ProviderOverride:
    provider_id: str
    api_key: str | None = None
    base_url: str | None = None
    custom_models: tuple[str, ...] = ()
    updated_at: str | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def get_provider_override(provider_id: str) -> ProviderOverride | None:
    """يعيد إعدادات المزوّد المحفوظة في قاعدة البيانات إن وُجدت."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT provider_id, api_key, base_url, custom_models, updated_at "
                "FROM provider_settings WHERE provider_id = ?",
                (provider_id,),
            ).fetchone()
    except sqlite3.OperationalError:
        # قد يُستدعى هذا قبل تهيئة الجداول في اختبارات وحدات مباشرة.
        return None
    if row is None:
        return None
    try:
        parsed_models = json.loads(row["custom_models"] or "[]")
    except (TypeError, ValueError):
        parsed_models = []
    models = tuple(str(item).strip() for item in parsed_models if str(item).strip()) if isinstance(parsed_models, list) else ()
    return ProviderOverride(
        provider_id=row["provider_id"],
        api_key=row["api_key"] or None,
        base_url=row["base_url"] or None,
        custom_models=models,
        updated_at=row["updated_at"],
    )


def upsert_provider_override(
    provider_id: str,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    custom_models: list[str] | tuple[str, ...] = (),
) -> ProviderOverride:
    """يحفظ إعدادات المزوّد أو يستبدلها داخل قاعدة البيانات المحلية."""
    timestamp = _now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO provider_settings (provider_id, api_key, base_url, custom_models, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(provider_id) DO UPDATE SET
                api_key = excluded.api_key,
                base_url = excluded.base_url,
                custom_models = excluded.custom_models,
                updated_at = excluded.updated_at
            """,
            (
                provider_id,
                api_key or None,
                base_url or None,
                json.dumps(list(custom_models), ensure_ascii=False),
                timestamp,
            ),
        )
    override = get_provider_override(provider_id)
    assert override is not None
    return override


def delete_provider_override(provider_id: str) -> bool:
    """يحذف إعدادات المزوّد المحفوظة في التطبيق ويعيد ما إذا كان هناك شيء محذوف."""
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM provider_settings WHERE provider_id = ?", (provider_id,))
        return cursor.rowcount > 0
