"""أداة استعلام قاعدة البيانات: قراءة فقط، ضمن جداول مسموحة، مع مهلة زمنية."""
from __future__ import annotations

import re
import sqlite3
import time
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from ..config import get_settings
from .base import BaseTool, ToolInputError

ALLOWED_TABLES = {"sales", "customers", "employees"}

_BUSINESS_SCHEMA_AR = (
    "الجداول المتاحة: "
    "sales (المبيعات: month، month_name، quarter، region، product، revenue، units، target)، "
    "customers (العملاء: name، segment، region، joined_date، lifetime_value، active)، "
    "employees (الموظفون: name، department، role، hire_date، salary، performance_score)."
)

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|"
    r"reindex|analyze|begin|commit|rollback|savepoint|release|truncate|grant|revoke|exec|execute)\b",
    re.IGNORECASE,
)


class DatabaseArgs(BaseModel):
    query: str = Field(
        ...,
        min_length=8,
        max_length=2000,
        description=(
            "استعلام قراءة واحد فقط يبدأ بـ SELECT أو WITH بصيغة لغة الاستعلامات البنيوية (SQL). "
            + _BUSINESS_SCHEMA_AR
        ),
    )
    limit: int = Field(default=25, ge=1, le=100, description="الحد الأقصى لعدد الصفوف المعادة (1 إلى 100).")


def _validate_query(query: str) -> str:
    text = query.strip()
    if text.endswith(";"):
        text = text[:-1].strip()
    if not text:
        raise ToolInputError("استعلام قاعدة البيانات فارغ.")
    if ";" in text:
        raise ToolInputError("يُسمح باستعلام واحد فقط، دون فواصل منقوطة داخلية.")
    if "--" in text or "/*" in text:
        raise ToolInputError("التعليقات غير مسموحة داخل الاستعلام.")
    if not re.match(r"^(select|with)\b", text, re.IGNORECASE):
        raise ToolInputError("أداة قاعدة البيانات تقبل استعلامات القراءة فقط التي تبدأ بـ SELECT أو WITH.")
    match = _FORBIDDEN.search(text)
    if match:
        raise ToolInputError(f"الاستعلام يحتوي على كلمة غير مسموحة في وضع القراءة فقط: {match.group(1)}.")
    lowered = text.lower()
    for hidden in ("sqlite_master", "sqlite_schema", "sqlite_temp_master", "wakil", "agents", "runs"):
        if re.search(rf"\b{hidden}\b", lowered):
            raise ToolInputError("الاستعلام يحاول الوصول إلى جدول غير مصرّح به.")
    return text


def _make_authorizer(extra_cte_names: set[str]):
    allowed = ALLOWED_TABLES | extra_cte_names

    def authorizer(action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            return sqlite3.SQLITE_OK if table in allowed else sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return authorizer


class DatabaseLookupTool(BaseTool):
    name: ClassVar[str] = "database_lookup"
    title_ar: ClassVar[str] = "البحث في قاعدة البيانات"
    description_ar: ClassVar[str] = (
        "تستعلم من قاعدة بيانات المبيعات والعملاء والموظفين باستخدام استعلام قراءة فقط "
        "بلغات الاستعلامات البنيوية (SQL). " + _BUSINESS_SCHEMA_AR
    )
    category_ar: ClassVar[str] = "بيانات"
    permission_ar: ClassVar[str] = "قراءة فقط (SELECT)"
    risk_ar: ClassVar[str] = "منخفض"
    example_ar: ClassVar[str] = "حلّل أداء المبيعات الشهرية لعام 2025."
    args_model: ClassVar[type[BaseModel]] = DatabaseArgs

    async def run(self, args: DatabaseArgs) -> dict[str, Any]:
        query = _validate_query(args.query)
        cte_names = {name.lower() for name in re.findall(r"(?:with|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+as\s*\(", query, re.IGNORECASE)}
        db_path = get_settings().business_db_path
        if not db_path.exists():
            raise ToolInputError("قاعدة البيانات التجريبية غير مهيأة. أعد تشغيل الخادم.")
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=3.0)
            conn.row_factory = sqlite3.Row
            conn.set_authorizer(_make_authorizer(cte_names))
            deadline = time.monotonic() + 2.5
            conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5000)
            cursor = conn.execute(query)
            fetched = cursor.fetchmany(args.limit + 1)
            columns = [col[0] for col in (cursor.description or [])]
        except sqlite3.DatabaseError as exc:
            message = str(exc).lower()
            if "not authorized" in message:
                raise ToolInputError("الاستعلام يحاول الوصول إلى جدول أو عملية غير مصرّح بها.") from exc
            if "interrupted" in message:
                raise ToolInputError("استغرق الاستعلام وقتاً أطول من الحد المسموح (2.5 ثانية).") from exc
            raise ToolInputError(f"تعذّر تنفيذ الاستعلام. تحقق من أسماء الجداول والأعمدة. التفصيل: {exc}") from exc
        finally:
            if conn is not None:
                conn.close()

        truncated = len(fetched) > args.limit
        rows_raw = fetched[: args.limit]
        rows: list[dict[str, Any]] = []
        for row in rows_raw:
            item: dict[str, Any] = {}
            for key in row.keys():
                value = row[key]
                if isinstance(value, bytes):
                    value = value.decode("utf-8", errors="replace")
                item[key] = value
            rows.append(item)
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "query_executed": query,
            "note_ar": "نتيجة قراءة فعلية من قاعدة البيانات المحلية؛ لم تُعدّل أي سجلات.",
        }
