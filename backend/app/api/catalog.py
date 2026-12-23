"""نقاط النهاية العامة: المزوّدون، الأدوات، الإحصاءات، الصحة."""
from __future__ import annotations

from fastapi import APIRouter

from ..repositories import get_stats
from ..runtime.providers import provider_catalog
from ..schemas import HealthOut, ProviderOut, StatsOut, ToolOut
from ..tools import get_registry

router = APIRouter(prefix="/api", tags=["عام"])


@router.get("/health", response_model=HealthOut, summary="فحص جاهزية الخدمة")
def api_health() -> HealthOut:
    return HealthOut(status="ok", app="وكيل", version="0.1.0", database="sqlite", demo_ready=True)


@router.get("/providers", response_model=list[ProviderOut], summary="مزوّدو النماذج اللغوية")
def api_providers() -> list[ProviderOut]:
    return [ProviderOut(**item) for item in provider_catalog()]


@router.get("/tools", response_model=list[ToolOut], summary="سجل الأدوات المتاحة")
def api_tools() -> list[ToolOut]:
    return [ToolOut(**item) for item in get_registry().catalog()]


@router.get("/stats", response_model=StatsOut, summary="إحصاءات التنفيذ المجمّعة")
def api_stats() -> StatsOut:
    return get_stats()
