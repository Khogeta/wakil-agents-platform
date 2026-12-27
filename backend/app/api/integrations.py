"""نقاط النهاية لإدارة التكاملات الخارجية (MCP و REST)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, status

from ..integrations import (
    IntegrationError,
    create_integration,
    delete_integration,
    get_external_tool_spec,
    integration_public,
    probe_integration,
    update_integration,
)
from ..integrations.oauth import (
    cancel_oauth,
    disconnect_oauth,
    get_oauth_status,
    sanitize_return_origin,
    start_oauth,
)
from ..integrations.store import get_integration, list_integrations
from ..schemas import (
    IntegrationCreate,
    IntegrationOut,
    IntegrationTestOut,
    IntegrationUpdate,
    OAuthStartIn,
    OAuthStartOut,
    OAuthStatusOut,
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


@router.post(
    "/{integration_id}/oauth/start",
    response_model=OAuthStartOut,
    summary="بدء ربط حساب MCP عبر OAuth في المتصفح",
)
def api_oauth_start(
    integration_id: str,
    request: Request,
    payload: OAuthStartIn | None = None,
) -> OAuthStartOut:
    integration = get_integration(integration_id)
    if integration is None:
        raise _not_found()
    options = payload or OAuthStartIn()
    candidate_origin = (
        options.return_origin.strip()
        or (request.headers.get("origin") or "").strip()
        or f"{request.url.scheme}://{request.url.netloc}"
    )
    return_origin = sanitize_return_origin(candidate_origin)
    try:
        result = start_oauth(
            integration,
            return_origin=return_origin,
            open_browser=options.open_browser,
        )
    except IntegrationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.message,
        ) from exc
    return OAuthStartOut(
        integration_id=result.integration_id,
        state=result.state,
        status="pending",
        authorization_url=result.authorization_url,
        redirect_uri=result.redirect_uri,
        expires_in=result.expires_in,
        browser_opened=result.browser_opened,
    )


@router.get(
    "/{integration_id}/oauth/status",
    response_model=OAuthStatusOut,
    summary="متابعة حالة ربط الحساب عبر OAuth",
)
def api_oauth_status(
    integration_id: str,
    state: str | None = Query(default=None, max_length=256),
) -> OAuthStatusOut:
    if get_integration(integration_id) is None:
        raise _not_found()
    return OAuthStatusOut(**get_oauth_status(integration_id, state))


@router.post(
    "/{integration_id}/oauth/cancel",
    response_model=OAuthStatusOut,
    summary="إلغاء محاولة ربط الحساب الجارية",
)
def api_oauth_cancel(integration_id: str) -> OAuthStatusOut:
    if get_integration(integration_id) is None:
        raise _not_found()
    return OAuthStatusOut(**cancel_oauth(integration_id))


@router.post(
    "/{integration_id}/oauth/disconnect",
    response_model=IntegrationOut,
    summary="فك ربط حساب OAuth وإبطال رموزه",
)
def api_oauth_disconnect(integration_id: str) -> IntegrationOut:
    integration = get_integration(integration_id)
    if integration is None:
        raise _not_found()
    if integration.kind != "mcp" or integration.auth_type != "oauth":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="فك الربط عبر OAuth متاح فقط لتكاملات MCP التي تستخدم مصادقة OAuth.",
        )
    disconnected = disconnect_oauth(integration_id)
    if disconnected is None:
        raise _not_found()
    return integration_public(disconnected)


__all__ = ["router", "get_external_tool_spec"]
