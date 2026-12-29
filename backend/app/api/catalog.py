"""نقاط النهاية العامة: المزوّدون وإعدادات اتصالهم، الأدوات، الإحصاءات، الصحة."""
from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, status

from ..config import APP_HOME, IS_FROZEN, get_settings
from ..integrations import build_tool_catalog
from ..provider_store import (
    delete_provider_override,
    get_provider_override,
    upsert_provider_override,
)
from ..repositories import get_stats
from ..runtime.provider_probe import ProviderProbeError, probe_provider
from ..runtime.providers import (
    PROVIDERS,
    ProviderSpec,
    is_valid_model_name,
    normalize_local_base_url,
    provider_catalog,
    provider_catalog_item,
)
from ..version import APP_VERSION
from ..storage_settings import (
    StorageSettingsError,
    get_workspace_paths,
    open_storage_target,
    reset_storage_settings,
    update_storage_settings,
)
from ..schemas import (
    HealthOut,
    ProviderOut,
    ProviderSettingsIn,
    ProviderTestOut,
    StatsOut,
    StorageOpenIn,
    StorageOpenOut,
    StorageOut,
    StorageSettingsIn,
    ToolOut,
)

router = APIRouter(prefix="/api", tags=["عام"])

_MAX_CUSTOM_MODELS = 64


@router.get("/health", response_model=HealthOut, summary="فحص جاهزية الخدمة")
def api_health() -> HealthOut:
    return HealthOut(status="ok", app="وكيل", version=APP_VERSION, database="sqlite", demo_ready=True)


def _storage_out() -> StorageOut:
    settings = get_settings()
    paths = get_workspace_paths()
    return StorageOut(
        files_dir=str(paths.files_dir),
        backups_dir=str(paths.backups_dir),
        screenshots_dir=str(paths.screenshots_dir),
        documents_dir=str(paths.documents_dir),
        skills_dir=str(paths.skills_dir),
        db_path=str(settings.db_path.resolve()),
        business_db_path=str(settings.business_db_path.resolve()),
        app_data_dir=str(APP_HOME.resolve()),
        is_desktop=IS_FROZEN,
        defaults={key: str(path) for key, path in paths.defaults.items()},
        customized=list(paths.customized),
    )


@router.get(
    "/storage",
    response_model=StorageOut,
    summary="مواقع الملفات والمجلدات الفعلية ومواقعها الافتراضية",
)
def api_storage() -> StorageOut:
    return _storage_out()


@router.put(
    "/storage",
    response_model=StorageOut,
    summary="حفظ مواقع مجلدات مساحة العمل (العمل والنسخ الاحتياطية واللقطات والمستندات والمهارات)",
)
def api_update_storage(payload: StorageSettingsIn) -> StorageOut:
    try:
        update_storage_settings(payload.model_dump(exclude_unset=True))
    except StorageSettingsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _storage_out()


@router.delete(
    "/storage",
    response_model=StorageOut,
    summary="إعادة جميع مواقع الملفات المخصصة إلى المواقع الافتراضية",
)
def api_reset_storage() -> StorageOut:
    try:
        reset_storage_settings()
    except StorageSettingsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _storage_out()


@router.post(
    "/storage/open",
    response_model=StorageOpenOut,
    summary="فتح موقع ملف أو مجلد من إعدادات الملفات في مستكشف ملفات النظام",
)
def api_open_storage(payload: StorageOpenIn) -> StorageOpenOut:
    try:
        path = open_storage_target(payload.target)
    except StorageSettingsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return StorageOpenOut(
        target=payload.target,
        path=str(path),
        message="تم فتح الموقع في مستكشف الملفات.",
    )


@router.get("/providers", response_model=list[ProviderOut], summary="مزوّدو النماذج اللغوية")
def api_providers() -> list[ProviderOut]:
    return [ProviderOut(**item) for item in provider_catalog()]


def _require_provider(provider_id: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="مزوّد النموذج المطلوب غير موجود.",
        )
    return spec


def _provider_response(provider_id: str) -> ProviderOut:
    item = provider_catalog_item(provider_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="مزوّد النموذج المطلوب غير موجود.",
        )
    return ProviderOut(**item)


def _validate_base_url(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "أدخل عنوان خدمة Ollama أو LM Studio، مثل http://localhost:11434/v1 "
                "أو http://localhost:1234/v1."
            ),
        )
    if any(char.isspace() for char in value):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="عنوان خدمة Ollama أو LM Studio يجب ألا يحتوي على مسافات أو أسطر جديدة.",
        )
    parsed = urlparse(value)
    try:
        parsed_port = parsed.port
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="رقم المنفذ في عنوان خدمة Ollama أو LM Studio غير صالح.",
        ) from exc
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed_port == 0
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "عنوان خدمة Ollama أو LM Studio غير صالح. أدخل عنواناً كاملاً يبدأ بـ "
                "http:// أو https:// مثل http://localhost:11434/v1."
            ),
        )
    return normalize_local_base_url(value)


def _clean_custom_models(raw_models: list[str] | None) -> list[str]:
    result: list[str] = []
    for raw in raw_models or []:
        value = raw.strip()
        if not value:
            continue
        if not is_valid_model_name(value):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"اسم النموذج «{value}» غير صالح. استخدم اسم النموذج كما يقدّمه المزوّد "
                    "(أحرف لاتينية وأرقام ورموز . _ : / @ + - دون مسافات، بحد أقصى 120 حرفاً)."
                ),
            )
        if value not in result:
            result.append(value)
    if len(result) > _MAX_CUSTOM_MODELS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"يمكن إضافة {_MAX_CUSTOM_MODELS} نموذجاً مخصصاً كحد أقصى لكل مزوّد.",
        )
    return result


@router.put(
    "/providers/{provider_id}",
    response_model=ProviderOut,
    summary="حفظ إعدادات اتصال مزوّد من داخل التطبيق",
)
def api_save_provider(provider_id: str, payload: ProviderSettingsIn) -> ProviderOut:
    spec = _require_provider(provider_id)
    if spec.is_demo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="المحاكي التجريبي المحلي جاهز دائماً ولا يحتاج إلى إعدادات اتصال.",
        )

    existing = get_provider_override(provider_id)
    if spec.requires_key:
        raw_key = (payload.api_key or "").strip()
        if raw_key:
            if any(char.isspace() for char in raw_key):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="مفتاح الواجهة البرمجية يجب ألا يحتوي على مسافات أو أسطر جديدة.",
                )
            if len(raw_key) < 8:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="مفتاح الواجهة البرمجية قصير جداً. تأكد من نسخه كاملاً.",
                )
        elif payload.custom_models is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"أدخل مفتاح الواجهة البرمجية (API Key) الخاص بمزوّد «{spec.title_ar}».",
            )
        custom_models = (
            _clean_custom_models(payload.custom_models)
            if payload.custom_models is not None
            else list(existing.custom_models if existing else [])
        )
        # تعديل النماذج المخصصة لا يمسح مفتاح التطبيق المحفوظ إن لم يُرسل مفتاح جديد.
        stored_key = raw_key or (existing.api_key if existing else None)
        upsert_provider_override(
            provider_id,
            api_key=stored_key,
            base_url=None,
            custom_models=custom_models,
        )
    else:
        base_url = _validate_base_url(payload.base_url)
        custom_models = _clean_custom_models(payload.custom_models)
        upsert_provider_override(
            provider_id,
            api_key=None,
            base_url=base_url,
            custom_models=custom_models,
        )

    return _provider_response(provider_id)


@router.delete(
    "/providers/{provider_id}",
    response_model=ProviderOut,
    summary="حذف إعدادات المزوّد المحفوظة في التطبيق",
)
def api_delete_provider(provider_id: str) -> ProviderOut:
    spec = _require_provider(provider_id)
    if spec.is_demo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="المحاكي التجريبي المحلي جاهز دائماً ولا يحتاج إلى إعدادات اتصال.",
        )
    if not delete_provider_override(provider_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="لا توجد إعدادات محفوظة داخل التطبيق لهذا المزوّد.",
        )
    return _provider_response(provider_id)


@router.post(
    "/providers/{provider_id}/test",
    response_model=ProviderTestOut,
    summary="اختبار الاتصال بمزوّد النموذج",
)
def api_test_provider(provider_id: str) -> ProviderTestOut:
    _require_provider(provider_id)
    try:
        result = probe_provider(provider_id)
    except ProviderProbeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.message,
        ) from exc
    return ProviderTestOut(
        ok=result.ok,
        message=result.message,
        latency_ms=result.latency_ms,
        available_models=result.available_models,
    )


@router.get("/tools", response_model=list[ToolOut], summary="سجل الأدوات المتاحة")
def api_tools() -> list[ToolOut]:
    return build_tool_catalog()


@router.get("/stats", response_model=StatsOut, summary="إحصاءات التنفيذ المجمّعة")
def api_stats() -> StatsOut:
    return get_stats()
