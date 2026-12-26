"""نقاط النهاية لإدارة التكاملات الخارجية (MCP و REST)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from ..integrations import (
    IntegrationError,
    create_integration,
    delete_integration,
    get_external_tool_spec,
    integration_public,
    probe_integration,
    update_integration,
)
from ..integrations.store import get_integration, list_integrations
from ..schemas import (
    IntegrationCreate,
    IntegrationOut,
    IntegrationTestOut,
    IntegrationUpdate,
)

router = APIRouter(prefix="/api/integrations", tags=["التكاملات"])


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="التكامل المطلوب غير موجود.",
    )


@router.get("", response_model=list[IntegrationOut], summary="قائمة التكاملات الخارجية")
def api_list_integrations() -> list[IntegrationOut]:
    return [integration_public(integration) for integration in list_integrations()]


@router.post(
    "",
    response_model=IntegrationOut,
    status_code=status.HTTP_201_CREATED,
    summary="إضافة تكامل MCP أو REST",
)
def api_create_integration(payload: IntegrationCreate) -> IntegrationOut:
    try:
        return create_integration(payload)
    except IntegrationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.message,
        ) from exc


@router.get("/{integration_id}", response_model=IntegrationOut, summary="تفاصيل تكامل")
def api_get_integration(integration_id: str) -> IntegrationOut:
    integration = get_integration(integration_id)
    if integration is None:
        raise _not_found()
    return integration_public(integration)


@router.patch("/{integration_id}", response_model=IntegrationOut, summary="تعديل إعدادات تكامل")
def api_update_integration(integration_id: str, payload: IntegrationUpdate) -> IntegrationOut:
    existing = get_integration(integration_id)
    if existing is None:
        raise _not_found()
    try:
        updated = update_integration(integration_id, payload)
    except IntegrationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.message,
        ) from exc
    if updated is None:
        raise _not_found()
    return updated


@router.delete("/{integration_id}", summary="حذف تكامل وإزالة أدواته من الوكلاء")
def api_delete_integration(integration_id: str) -> dict[str, str]:
    existing = get_integration(integration_id)
    if existing is None:
        raise _not_found()
    delete_integration(integration_id)
    return {
        "message": (
            f"تم حذف التكامل «{existing.name}» وإزالة أدواته من قوائم الوكلاء. "
            "التنفيذات السابقة التي استخدمته تبقى محفوظة في السجل."
        )
    }


@router.post(
    "/{integration_id}/test",
    response_model=IntegrationTestOut,
    summary="اختبار الاتصال وتحديث أدوات التكامل",
)
def api_test_integration(integration_id: str) -> IntegrationTestOut:
    if get_integration(integration_id) is None:
        raise _not_found()
    result = probe_integration(integration_id)
    if result is None:
        raise _not_found()
    return result


__all__ = ["router", "get_external_tool_spec"]
