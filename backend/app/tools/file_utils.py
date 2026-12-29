"""مساعدات مشتركة لأدوات الملفات: حصر المسارات، النسخ الاحتياطي، والكتابة الذرّية."""
from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..storage_settings import get_workspace_paths
from .base import ToolInputError

MAX_FILE_CHARS = 100_000
MAX_EDIT_RESULT_CHARS = 250_000

_BAD_PATH_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
_SENSITIVE_TOKENS = {
    "hr", "policy", "policies", "pricing", "price", "salary", "salaries", "payroll",
    "contract", "contracts", "legal", "finance", "financial", "sales", "revenue",
    "customer", "customers", "employee", "employees", "company", "overview",
    "confidential", "private", "secret", "secrets", "password", "passwords",
    "credential", "credentials",
}
_SENSITIVE_ARABIC = (
    "سياس", "راتب", "رواتب", "عقد", "مالي", "مبيعات", "عميل", "موظف", "سري", "خاص",
)


def resolve_inside_files_dir(raw_path: str) -> tuple[Path, Path, str]:
    """يعيد (المجلد الأساسي، المسار المطلق الآمن، المسار النسبي المعياري)."""
    base = get_workspace_paths().files_dir
    base.mkdir(parents=True, exist_ok=True)
    raw = raw_path.strip().replace("\\", "/")
    if not raw:
        raise ToolInputError("مسار الملف مطلوب.")
    if raw.startswith("/") or raw.endswith("/") or _BAD_PATH_CHARS.search(raw):
        raise ToolInputError(
            "المسار غير مسموح به. استخدم مساراً نسبياً بسيطاً داخل مجلد المعرفة دون مسارات مطلقة أو رموز غير صالحة."
        )
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ToolInputError(
            "المسار غير مسموح به. لا يُسمح باستخدام «..» أو أجزاء مسار فارغة داخل مجلد المعرفة."
        )
    for part in parts:
        if part != part.strip() or part.endswith("."):
            raise ToolInputError("المسار غير مسموح به. أسماء المجلدات والملفات يجب ألا تنتهي بمسافة أو نقطة.")
        if part.split(".")[0].upper() in _WINDOWS_RESERVED:
            raise ToolInputError(f"اسم الملف أو المجلد «{part}» محجوز في نظام التشغيل وغير مسموح به.")

    current = base
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ToolInputError("لا يُسمح بالعمل على روابط رمزية داخل مجلد المعرفة.")

    target = (base.joinpath(*parts)).resolve()
    if not target.is_relative_to(base):
        raise ToolInputError("لا يُسمح بالوصول أو الكتابة خارج مجلد المعرفة المصرّح به.")
    relative = target.relative_to(base).as_posix()
    return base, target, relative


def looks_sensitive(relative_path: str) -> bool:
    """تصنيف تحفظي لملفات المعرفة التي قد تحمل سياسات أو بيانات حسّاسة."""
    lowered = relative_path.lower()
    tokens = re.split(r"[^a-z0-9]+", Path(lowered).stem)
    if any(token in _SENSITIVE_TOKENS for token in tokens if token):
        return True
    return any(marker in lowered for marker in _SENSITIVE_ARABIC)


def write_backup(base: Path, relative: str, raw: bytes) -> Path:
    """يحفظ نسخة احتياطية من الملف الأصلي قبل أي تعديل في مجلد منفصل."""
    backups = get_workspace_paths().backups_dir
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    safe_name = relative.replace("/", "__")[:120]
    try:
        backups.mkdir(parents=True, exist_ok=True)
        counter = 0
        while True:
            suffix = "" if counter == 0 else f"-{counter}"
            candidate = backups / f"{stamp}{suffix}__{safe_name}"
            try:
                with candidate.open("xb") as handle:
                    handle.write(raw)
                return candidate
            except FileExistsError:
                counter += 1
    except OSError as exc:
        raise ToolInputError(
            "تعذّر إنشاء نسخة احتياطية من الملف قبل التعديل؛ لم يُعدَّل الملف."
        ) from exc


def atomic_write_bytes(target: Path, data: bytes, relative: str) -> None:
    """يكتب الملف كاملاً عبر ملف مؤقت ثم يستبدله لتفادي الكتابة الجزئية."""
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as handle:
            handle.write(data)
        os.replace(temp, target)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ToolInputError(
            f"تعذّر كتابة الملف «{relative}». تحقق من الصلاحيات والمساحة المتاحة."
        ) from exc
