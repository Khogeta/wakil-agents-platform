"""واجهة المراقبة والتقييم: لوحة المتابعة، اللقطات الدورية، وتكامل Langfuse."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from ..monitoring import (
    LangfuseError,
    collect_snapshot,
    delete_langfuse_settings,
    export_pending_runs,
    get_langfuse_settings,
    get_overview,
    list_snapshots,
    save_langfuse_settings,
    test_langfuse_connection,
)
from ..schemas import (
    LangfuseExportOut,
    LangfuseSettingsIn,
    LangfuseSettingsOut,
    LangfuseTestOut,
    MetricsSnapshotOut,
    MonitoringOverviewOut,
)

router = APIRouter(prefix="/api/monitoring", tags=["المراقبة"])


@router.get(
    "/overview",
    response_model=MonitoringOverviewOut,
    summary="لوحة المراقبة: المؤشرات والجودة والاتجاهات اليومية",
)
def api_monitoring_overview(
    days: int = Query(default=14, ge=1, le=90, description="عدد الأيام المشمولة"),
    snapshots_limit: int = Query(default=12, ge=1, le=60, description="عدد اللقطات الدورية"),
) -> MonitoringOverviewOut:
    return get_overview(days=days, snapshots_limit=snapshots_limit)


@router.get(
    "/snapshots",
    response_model=list[MetricsSnapshotOut],
    summary="قائمة اللقطات الدورية المحفوظة",
)
def api_monitoring_snapshots(
    limit: int = Query(default=30, ge=1, le=200),
) -> list[MetricsSnapshotOut]:
    return list_snapshots(limit)


@router.post(
    "/snapshots",
    response_model=MetricsSnapshotOut,
    status_code=status.HTTP_201_CREATED,
    summary="التقاط لقطة مقاييس جديدة الآن",
)
def api_create_monitoring_snapshot(
    window_hours: int = Query(default=24, ge=1, le=720, description="نافذة القياس بالساعات"),
) -> MetricsSnapshotOut:
    return collect_snapshot(window_hours=window_hours, source="manual")


@router.get(
    "/langfuse",
    response_model=LangfuseSettingsOut,
    summary="إعدادات تكامل Langfuse وحالة التصدير",
)
def api_langfuse_settings() -> LangfuseSettingsOut:
    return get_langfuse_settings()


@router.put(
    "/langfuse",
    response_model=LangfuseSettingsOut,
    summary="حفظ إعدادات Langfuse",
)
def api_save_langfuse_settings(payload: LangfuseSettingsIn) -> LangfuseSettingsOut:
    try:
        return save_langfuse_settings(payload)
    except LangfuseError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete(
    "/langfuse",
    response_model=LangfuseSettingsOut,
    summary="حذف إعدادات Langfuse المحفوظة داخل التطبيق",
)
def api_delete_langfuse_settings() -> LangfuseSettingsOut:
    return delete_langfuse_settings()


@router.post(
    "/langfuse/test",
    response_model=LangfuseTestOut,
    summary="اختبار الاتصال بخدمة Langfuse",
)
async def api_test_langfuse() -> LangfuseTestOut:
    return await test_langfuse_connection()


@router.post(
    "/langfuse/export",
    response_model=LangfuseExportOut,
    summary="تصدير التنفيذات غير المصدَّرة إلى Langfuse",
)
async def api_export_langfuse(
    limit: int = Query(default=50, ge=1, le=200),
) -> LangfuseExportOut:
    try:
        return await export_pending_runs(limit=limit)
    except LangfuseError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
