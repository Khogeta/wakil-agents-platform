"""إعدادات مواقع ملفات مساحة العمل: القيم الافتراضية، تجاوزات المستخدم المحفوظة، والتحقق من المسارات."""
from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from .config import get_settings
from .db import get_db
from .repositories import now_iso

# المفاتيح القابلة للتعديل من الواجهة (أسماء حقول StorageOut / storage_settings).
EDITABLE_KEYS: tuple[str, ...] = (
    "files_dir",
    "backups_dir",
    "screenshots_dir",
    "documents_dir",
    "skills_dir",
)

FIELD_LABELS_AR: dict[str, str] = {
    "files_dir": "مجلد عمل الوكلاء وملفات المعرفة",
    "backups_dir": "مجلد النسخ الاحتياطية",
    "screenshots_dir": "مجلد لقطات الشاشة",
    "documents_dir": "مجلد المستندات المرفوعة",
    "skills_dir": "مجلد مكتبة المهارات",
}


class StorageSettingsError(Exception):
    """خطأ في إعدادات موقع الملفات برسالة عربية مناسبة."""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class WorkspacePaths:
    files_dir: Path
    backups_dir: Path
    screenshots_dir: Path
    documents_dir: Path
    skills_dir: Path
    defaults: dict[str, Path]
    customized: tuple[str, ...]


def default_workspace_paths() -> dict[str, Path]:
    """يعيد المسارات الافتراضية المستمدة من الإعدادات/متغيرات البيئة."""
    settings = get_settings()
    files_dir = settings.data_files_dir.expanduser()
    backups_dir = (
        settings.backups_dir.expanduser()
        if settings.backups_dir is not None
        else (files_dir.parent / "file_backups")
    )
    return {
        "files_dir": _safe_resolve(files_dir),
        "backups_dir": _safe_resolve(backups_dir),
        "screenshots_dir": _safe_resolve(settings.screenshots_dir.expanduser()),
        "documents_dir": _safe_resolve(settings.documents_dir.expanduser()),
        "skills_dir": _safe_resolve(settings.skills_dir.expanduser()),
    }


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path.absolute()


def _load_override_row() -> dict[str, str]:
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM storage_settings WHERE id = 1").fetchone()
    except sqlite3.OperationalError:
        return {}
    if row is None:
        return {}
    return {
        key: str(row[key] or "").strip()
        for key in EDITABLE_KEYS
        if key in row.keys()
    }


def get_workspace_paths(*, create: bool = True) -> WorkspacePaths:
    """يدمج التجاوزات المحفوظة في التطبيق فوق القيم الافتراضية/البيئة."""
    defaults = default_workspace_paths()
    overrides = _load_override_row()
    effective: dict[str, Path] = {}
    customized: list[str] = []
    for key in EDITABLE_KEYS:
        raw = overrides.get(key, "")
        if raw:
            path = _safe_resolve(Path(raw).expanduser())
            effective[key] = path
            customized.append(key)
        else:
            effective[key] = defaults[key]
    if create:
        for path in effective.values():
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise StorageSettingsError(
                    f"تعذّر إنشاء المجلد «{path}» أو الوصول إليه. تحقق من الصلاحيات والمسار."
                ) from exc
    return WorkspacePaths(
        files_dir=effective["files_dir"],
        backups_dir=effective["backups_dir"],
        screenshots_dir=effective["screenshots_dir"],
        documents_dir=effective["documents_dir"],
        skills_dir=effective["skills_dir"],
        defaults=defaults,
        customized=tuple(customized),
    )


def validate_storage_dir(raw: str, field: str) -> Path:
    """يتحقق من أن المسار مطلق ومجلد صالح وقابل للكتابة (وينشئه إن لم يوجد)."""
    value = str(raw or "").strip()
    if not value:
        raise StorageSettingsError("أدخل مسار مجلد صالحاً.")
    if any(ch in value for ch in ("\x00", "\r", "\n")):
        raise StorageSettingsError("مسار المجلد يحتوي على رموز غير صالحة.")
    if len(value) > 600:
        raise StorageSettingsError("مسار المجلد طويل جداً.")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise StorageSettingsError(
            "أدخل مساراً مطلقاً للمجلد (مثل C:\\Users\\Name\\Wakil\\files)."
        )
    candidate = _safe_resolve(candidate)
    if candidate.exists() and not candidate.is_dir():
        raise StorageSettingsError(
            f"المسار «{candidate}» يشير إلى ملف وليس مجلداً. اختر مسار مجلد."
        )
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / f".wakil-write-test-{uuid.uuid4().hex[:10]}"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        label = FIELD_LABELS_AR.get(field, "المجلد")
        raise StorageSettingsError(
            f"تعذّر إنشاء أو الكتابة في {label} على المسار «{candidate}». تحقق من الصلاحيات."
        ) from exc
    return candidate


def update_storage_settings(values: dict[str, str | None]) -> WorkspacePaths:
    """يحفظ تجاوزات مواقع الملفات؛ القيمة الفارغة تعيد الحقل إلى الافتراضي."""
    current = _load_override_row()
    defaults = default_workspace_paths()
    updated = dict(current)
    for key in EDITABLE_KEYS:
        if key not in values:
            continue
        raw = values[key]
        if raw is None or not str(raw).strip():
            updated[key] = ""
            continue
        candidate = validate_storage_dir(str(raw), key)
        # إذا أعاد المستخدم اختيار المسار الافتراضي نفسه فلا نعتبره تخصيصاً.
        updated[key] = "" if candidate == defaults[key] else str(candidate)
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO storage_settings (
                id, files_dir, backups_dir, screenshots_dir, documents_dir, skills_dir, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                files_dir = excluded.files_dir,
                backups_dir = excluded.backups_dir,
                screenshots_dir = excluded.screenshots_dir,
                documents_dir = excluded.documents_dir,
                skills_dir = excluded.skills_dir,
                updated_at = excluded.updated_at
            """,
            (
                updated.get("files_dir", ""),
                updated.get("backups_dir", ""),
                updated.get("screenshots_dir", ""),
                updated.get("documents_dir", ""),
                updated.get("skills_dir", ""),
                timestamp,
            ),
        )
    return get_workspace_paths()


def reset_storage_settings() -> WorkspacePaths:
    """يمسح جميع التجاوزات المحفوظة ويعود إلى المسارات الافتراضية/البيئة."""
    with get_db() as conn:
        conn.execute("DELETE FROM storage_settings WHERE id = 1")
    return get_workspace_paths()
