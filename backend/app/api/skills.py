"""نقاط النهاية الخاصة بمكتبة المهارات: العرض وإعادة التحميل الديناميكي من الملفات."""
from __future__ import annotations

from fastapi import APIRouter

from ..schemas import SkillCatalogOut
from ..skills import get_skill_catalog, reload_skills

router = APIRouter(prefix="/api/skills", tags=["المهارات"])


@router.get("", response_model=SkillCatalogOut, summary="مكتبة المهارات المحمّلة من الملفات")
def api_skills() -> SkillCatalogOut:
    return get_skill_catalog()


@router.post("/reload", response_model=SkillCatalogOut, summary="إعادة تحميل المهارات من الملفات")
def api_reload_skills() -> SkillCatalogOut:
    return reload_skills()
