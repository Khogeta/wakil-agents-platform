"""تحميل حِزَم المهارات ديناميكياً من ملفات JSON وفحص صلاحيات تركيبها.

المهارة ملف JSON منظم يصف منهجية عمل قابلة لإعادة الاستخدام، مع قائمة الأدوات
التي تتطلبها (`required_tools`). لا تمنح المهارة نفسها أي أداة: يجب أن يكون الوكيل
مصرّحاً له بكل الأدوات المطلوبة قبل تركيبها عليه، ويُعاد فحص ذلك عند كل تنفيذ.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..config import get_settings
from ..integrations import get_external_tool_spec, tool_exists
from ..schemas import AgentOut, SkillBase, SkillCatalogOut, SkillLoadErrorOut, SkillOut
from ..tools import get_registry

logger = logging.getLogger("wakil.skills")


class SkillValidationError(Exception):
    """رفض تركيب مهارة على وكيل (غير موجودة، أو تتطلب أدوات غير مصرّح بها)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class _CacheEntry:
    key: str
    fingerprint: tuple[tuple[str, int, int], ...]
    catalog: SkillCatalogOut


_cache: _CacheEntry | None = None
_lock = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _fingerprint(directory: Path) -> tuple[tuple[str, int, int], ...]:
    """بصمة خفيفة (الاسم، وقت التعديل، الحجم) لاكتشاف تغيّر ملفات المهارات تلقائياً."""
    entries: list[tuple[str, int, int]] = []
    try:
        paths = sorted(directory.glob("*.json"))
    except OSError:
        return ()
    for path in paths:
        try:
            stat = path.stat()
            entries.append((path.name, stat.st_mtime_ns, stat.st_size))
        except OSError:
            entries.append((path.name, -1, -1))
    return tuple(entries)


def _validation_message(exc: ValidationError) -> str:
    fields: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()) if str(part)) or "الملف"
        if location not in fields:
            fields.append(location)
    return "تعريف المهارة غير صالح. تحقق من الحقول: " + "، ".join(fields) + "."


def _load_catalog(directory: Path) -> SkillCatalogOut:
    directory.mkdir(parents=True, exist_ok=True)
    items: list[SkillOut] = []
    errors: list[SkillLoadErrorOut] = []
    seen: dict[str, str] = {}

    for path in sorted(directory.glob("*.json")):
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(
                SkillLoadErrorOut(
                    file=path.name,
                    message=(
                        f"ملف JSON غير صالح (السطر {exc.lineno}، العمود {exc.colno}). "
                        "تحقق من الفواصل والأقواس وعلامات الاقتباس."
                    ),
                )
            )
            continue
        except UnicodeDecodeError:
            errors.append(
                SkillLoadErrorOut(
                    file=path.name,
                    message="تعذّرت قراءة الملف بترميز UTF-8. احفظ الملف بترميز UTF-8 ثم أعد التحميل.",
                )
            )
            continue
        except OSError as exc:
            errors.append(SkillLoadErrorOut(file=path.name, message=f"تعذّرت قراءة الملف: {exc.strerror or exc}."))
            continue

        if not isinstance(raw, dict):
            errors.append(
                SkillLoadErrorOut(
                    file=path.name,
                    message="يجب أن يكون جذر الملف كائن JSON يحتوي حقول تعريف المهارة.",
                )
            )
            continue

        try:
            base = SkillBase.model_validate(raw)
        except ValidationError as exc:
            errors.append(SkillLoadErrorOut(file=path.name, message=_validation_message(exc)))
            continue

        unknown = [name for name in base.required_tools if not tool_exists(name)]
        if unknown:
            errors.append(
                SkillLoadErrorOut(
                    file=path.name,
                    message=(
                        f"المهارة «{base.name}» تطلب أدوات غير مسجّلة في سجل المنصة: "
                        + "، ".join(unknown)
                        + "."
                    ),
                )
            )
            continue

        if base.id in seen:
            errors.append(
                SkillLoadErrorOut(
                    file=path.name,
                    message=(
                        f"المعرّف «{base.id}» مكرّر؛ تم تجاهل هذا الملف لأن الملف «{seen[base.id]}» "
                        "يعرّف المهارة نفسها أولاً."
                    ),
                )
            )
            continue

        seen[base.id] = path.name
        items.append(SkillOut(**base.model_dump(), source_file=path.name))

    return SkillCatalogOut(items=items, errors=errors, count=len(items), loaded_at=_now_iso())


def get_skill_catalog(*, force_reload: bool = False) -> SkillCatalogOut:
    """يعيد كتالوج المهارات المحمّل من القرص، ويلتقط أي تغيير في الملفات تلقائياً."""
    global _cache
    settings = get_settings()
    directory = settings.skills_dir
    try:
        directory.mkdir(parents=True, exist_ok=True)
        key = str(directory.resolve())
    except OSError:
        key = str(directory)
    fingerprint = _fingerprint(directory)

    with _lock:
        if (
            not force_reload
            and _cache is not None
            and _cache.key == key
            and _cache.fingerprint == fingerprint
        ):
            return _cache.catalog
        catalog = _load_catalog(directory)
        _cache = _CacheEntry(key=key, fingerprint=fingerprint, catalog=catalog)
        return catalog


def reload_skills() -> SkillCatalogOut:
    """إعادة قراءة جميع ملفات المهارات من القرص وتجاهل النسخة المخزّنة مؤقتاً."""
    return get_skill_catalog(force_reload=True)


def reset_skill_cache() -> None:
    """تفريغ الذاكرة المؤقتة (يُستخدم في الاختبارات وعند تغيير مجلد المهارات)."""
    global _cache
    with _lock:
        _cache = None


def _required_tool_labels(names: list[str]) -> str:
    registry = get_registry()
    labels: list[str] = []
    for name in names:
        if registry.has(name):
            labels.append(f"{registry.get(name).title_ar} ({name})")
        else:
            spec = get_external_tool_spec(name)
            labels.append(f"{spec.title_ar} ({name})" if spec else name)
    return "، ".join(labels)


def validate_skill_mounts(skill_ids: list[str], allowed_tools: list[str]) -> list[SkillOut]:
    """يتحقق من وجود المهارات ومن أن جميع أدواتها المطلوبة مصرّح بها للوكيل.

    يُستخدم قبل حفظ إعدادات الوكيل، فلا يمكن تركيب مهارة تمنح أو تفترض أدوات
    غير مفعّلة. يرفع `SkillValidationError` برسالة عربية واضحة عند الرفض.
    """
    catalog = get_skill_catalog()
    by_id = {skill.id: skill for skill in catalog.items}
    allowed = set(allowed_tools)
    mounted: list[SkillOut] = []

    for skill_id in skill_ids:
        skill = by_id.get(skill_id)
        if skill is None:
            raise SkillValidationError(
                f"المهارة «{skill_id}» غير موجودة في مكتبة المهارات. أعد تحميل المكتبة أو اختر مهارة متاحة."
            )
        missing = [name for name in skill.required_tools if name not in allowed]
        if missing:
            raise SkillValidationError(
                f"لا يمكن تركيب المهارة «{skill.name}» لأنها تتطلب أدوات غير مصرّح بها لهذا الوكيل: "
                f"{_required_tool_labels(missing)}. فعّل الأدوات المطلوبة أولاً."
            )
        mounted.append(skill)
    return mounted


def resolve_agent_skills(agent: AgentOut) -> tuple[list[SkillOut], list[dict[str, str]]]:
    """يعيد المهارات القابلة للتركيب فعلياً على الوكيل وقت التنفيذ.

    أي مهارة اختفت من المكتبة أو أصبحت تتطلب أداة غير مفعّلة تُستبعد بأمان
    وتُسجّل في القائمة الثانية دون منح أي صلاحية إضافية.
    """
    catalog = get_skill_catalog()
    by_id = {skill.id: skill for skill in catalog.items}
    allowed = set(agent.tools)
    mounted: list[SkillOut] = []
    skipped: list[dict[str, str]] = []

    for skill_id in agent.skills:
        skill = by_id.get(skill_id)
        if skill is None:
            skipped.append({"id": skill_id, "reason": "المهارة غير موجودة في مكتبة المهارات الحالية."})
            continue
        missing = [name for name in skill.required_tools if name not in allowed]
        if missing:
            skipped.append(
                {
                    "id": skill_id,
                    "skill": skill.name,
                    "reason": f"أدوات مطلوبة غير مصرّح بها: {'، '.join(missing)}",
                }
            )
            continue
        mounted.append(skill)
    return mounted, skipped
