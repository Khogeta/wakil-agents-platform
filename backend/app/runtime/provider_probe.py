"""فحص اتصال مزوّد النموذج باستخدام الإعدادات المحفوظة داخل التطبيق."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .providers import PROVIDERS, resolve_provider


class ProviderProbeError(Exception):
    """فشل فحص الاتصال برسالة عربية واضحة للمستخدم."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class ProbeResult:
    ok: bool
    message: str
    latency_ms: int = 0
    available_models: list[str] = field(default_factory=list)


def _extract_model_ids(payload: Any) -> list[str]:
    items = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    models: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = item.get("id") or item.get("name") or item.get("model")
        if isinstance(raw, str) and raw.strip() and raw.strip() not in models:
            models.append(raw.strip())
    return models


def _probe_url(provider_id: str, base_url: str) -> str:
    root = base_url.rstrip("/")
    if provider_id == "openrouter":
        # نقطة نهاية مخصصة للتحقق من صلاحية المفتاح دون استهلاك رموز.
        return f"{root}/key"
    return f"{root}/models"


def probe_provider(provider_id: str) -> ProbeResult:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise ProviderProbeError("مزوّد النموذج المطلوب غير موجود.")
    if spec.is_demo:
        return ProbeResult(
            ok=True,
            message="المحاكي التجريبي المحلي جاهز ويعمل دون اتصال خارجي.",
            latency_ms=0,
            available_models=["demo-agent"],
        )

    resolved = resolve_provider(spec)
    if spec.requires_key and not resolved.api_key:
        raise ProviderProbeError(
            f"أضف مفتاح «{spec.title_ar}» أولاً من هذه الصفحة ثم أعد اختبار الاتصال."
        )
    base_url = (resolved.base_url or spec.base_url or "").strip()
    if not base_url:
        raise ProviderProbeError("عنوان خدمة المزوّد غير مضبوط. أدخل العنوان ثم أعد المحاولة.")

    url = _probe_url(spec.id, base_url)
    headers = {"Accept": "application/json"}
    if resolved.api_key:
        headers["Authorization"] = f"Bearer {resolved.api_key}"
    elif spec.id == "ollama":
        headers["Authorization"] = "Bearer ollama"

    started = time.perf_counter()
    try:
        response = httpx.get(url, headers=headers, timeout=httpx.Timeout(12.0))
    except httpx.TimeoutException as exc:
        raise ProviderProbeError(
            f"انتهت مهلة الاتصال بخدمة «{spec.title_ar}». تحقق من العنوان واتصال الشبكة ثم أعد المحاولة."
        ) from exc
    except httpx.HTTPError as exc:
        raise ProviderProbeError(
            f"تعذّر الاتصال بخدمة «{spec.title_ar}». تحقق من تشغيل الخدمة أو عنوانها واتصال الإنترنت."
        ) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    if response.status_code in (401, 403):
        raise ProviderProbeError(
            f"رفض مزوّد «{spec.title_ar}» المفتاح المحفوظ. تحقق من نسخ المفتاح كاملاً أو أنشئ مفتاحاً جديداً."
        )
    if response.status_code == 429:
        raise ProviderProbeError(
            f"المزوّد «{spec.title_ar}» رفض الطلب بسبب تجاوز الحد أو نفاد الرصيد. حاول لاحقاً أو تحقق من خطتك."
        )
    if response.status_code >= 400:
        raise ProviderProbeError(
            f"أعاد مزوّد «{spec.title_ar}» رمز الخطأ {response.status_code}. "
            "تحقق من عنوان الخدمة وصلاحية المفتاح."
        )

    try:
        payload = response.json()
    except ValueError:
        payload = None
    models = _extract_model_ids(payload)

    if spec.id == "ollama":
        message = (
            f"الاتصال ناجح بخدمة Ollama المحلية. النماذج المكتشفة: {len(models)}."
            if models
            else "الاتصال ناجح بخدمة Ollama المحلية."
        )
        return ProbeResult(
            ok=True,
            message=message,
            latency_ms=elapsed_ms,
            available_models=models[:20],
        )
    return ProbeResult(
        ok=True,
        message=f"الاتصال ناجح والمفتاح مقبول لدى «{spec.title_ar}».",
        latency_ms=elapsed_ms,
    )
