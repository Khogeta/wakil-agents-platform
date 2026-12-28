"""مزوّدو النماذج اللغوية: كتالوج المزوّدين ومحوّل الاستدعاء الموحّد."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from .token_policy import output_limits_for

# أسماء النماذج لدى المزوّدين قد تتضمن نقاطاً وشرطات وشرطات مائلة ونقطتين ورموزاً مثل @ و+.
# إصدار Anthropic Messages API المطلوب في ترويسة كل طلب.
ANTHROPIC_VERSION = "2023-06-01"

MODEL_NAME_MAX_LENGTH = 120
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,119}$")


def is_valid_model_name(value: str) -> bool:
    """يتحقق من صيغة اسم النموذج فقط، دون قصره على قائمة اقتراحات ثابتة."""
    return isinstance(value, str) and bool(_MODEL_NAME_RE.fullmatch(value))


def normalize_local_base_url(raw: str) -> str:
    """يحوّل عناوين الخدمات المحلية الشائعة إلى عنوان أساسي متوافق مع OpenAI.

    أمثلة: عنوان محادثة LM Studio الأصلي ``/api/v1/chat`` أو عنوان محادثة Ollama
    الأصلي ``/api/chat`` أو العنوان الكامل ``/v1/chat/completions`` كلها تُختصر
    إلى العنوان الأساسي المتوافق مع OpenAI مثل ``http://localhost:1234/v1``.
    """
    value = (raw or "").strip().rstrip("/")
    if not value:
        return value
    parts = urlsplit(value)
    path = parts.path.rstrip("/")
    lowered = path.lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    is_local_lmstudio = parts.hostname in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or port == 1234

    if lowered.endswith("/api/v1/chat"):
        prefix = path[: -len("/api/v1/chat")]
        path = f"{prefix}/v1" if prefix else "/v1"
    elif lowered.endswith("/api/v1/models"):
        prefix = path[: -len("/api/v1/models")]
        path = f"{prefix}/v1" if prefix else "/v1"
    elif lowered.endswith("/api/v1") and is_local_lmstudio:
        prefix = path[: -len("/api/v1")]
        path = f"{prefix}/v1" if prefix else "/v1"
    elif lowered.endswith("/chat/completions"):
        path = path[: -len("/chat/completions")]
    elif lowered.endswith("/models"):
        path = path[: -len("/models")]
    elif lowered.endswith("/api/chat"):
        prefix = path[: -len("/api/chat")]
        path = f"{prefix}/v1" if prefix else "/v1"
    elif lowered.endswith("/api/generate"):
        prefix = path[: -len("/api/generate")]
        path = f"{prefix}/v1" if prefix else "/v1"

    if path.lower().endswith("/api/v1") and is_local_lmstudio:
        prefix = path[: -len("/api/v1")]
        path = f"{prefix}/v1" if prefix else "/v1"

    if path in ("", "/"):
        path = "/v1"
    return urlunsplit((parts.scheme, parts.netloc, path.rstrip("/"), "", ""))


class LLMError(Exception):
    """خطأ في الاتصال بمزوّد النموذج اللغوي برسالة عربية مناسبة للمستخدم."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model_used: str = ""
    # سبب توقف التوليد لدى المزوّد مثل stop أو length (سقف الإخراج).
    finish_reason: str = ""
    # سقف رموز الإخراج المطبّق فعلياً على هذا الاستدعاء (0 إذا لم يُطبّق سقف).
    max_output_tokens: int = 0
    # هل خُفِّض السقف تلقائياً بسبب حد الرصيد لدى المزوّد؟
    cap_adjusted: bool = False


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    title_ar: str
    description_ar: str
    models: tuple[str, ...]
    requires_key: bool
    is_demo: bool = False
    api_key_attr: str | None = None
    base_url: str | None = None
    base_url_attr: str | None = None
    supports_base_url: bool = False
    supports_custom_models: bool = False
    is_local: bool = False
    key_hint_ar: str = ""
    notes_ar: str = ""


@dataclass(frozen=True)
class ResolvedProvider:
    """القيم الفعلية لاتصال المزوّد بعد دمج إعدادات التطبيق مع متغيرات البيئة."""

    api_key: str | None = None
    base_url: str | None = None
    key_source: str | None = None
    custom_models: tuple[str, ...] = ()
    saved_in_app: bool = False


PROVIDERS: dict[str, ProviderSpec] = {
    "demo": ProviderSpec(
        id="demo",
        title_ar="المحاكي التجريبي المحلي",
        description_ar=(
            "محرّك تجريبي مجاني يعمل دون اتصال خارجي. يفهم المهام العربية الشائعة، "
            "يختار الأدوات المفعّلة، ثم يصوغ إجابة من نتائجها الفعلية. مناسب لتجربة المنصة."
        ),
        models=("demo-agent",),
        requires_key=False,
        is_demo=True,
        notes_ar="لا يستهلك أي رموز حقيقية ولا يرسل بياناتك إلى أي خدمة خارجية.",
    ),
    "openai": ProviderSpec(
        id="openai",
        title_ar="أوبن إيه آي (OpenAI)",
        description_ar="مزوّد نماذج لغوية سحابية من OpenAI، ومنها عائلة GPT-6.3 Astra وGPT-6.2 Sol وGPT-6 Luna.",
        models=("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"),
        requires_key=True,
        api_key_attr="openai_api_key",
        base_url="https://api.openai.com/v1",
        supports_custom_models=True,
        key_hint_ar="أدخل مفتاح OpenAI من صفحة «المزوّدون» داخل التطبيق. (المتغير الاختياري للخادم: OPENAI_API_KEY)",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key) واتصالاً بالإنترنت. يمكن استخدام أي اسم نموذج يدعمه حسابك.",
    ),
    "anthropic": ProviderSpec(
        id="anthropic",
        title_ar="أنثروبيك (Claude)",
        description_ar=(
            "مزوّد نماذج Claude من Anthropic عبر واجهة Anthropic Messages API الرسمية، "
            "ومنها Claude Opus وClaude Sonnet وClaude Haiku."
        ),
        models=("claude-opus-5.5", "claude-sonnet-5.5", "claude-haiku-5.5"),
        requires_key=True,
        api_key_attr="anthropic_api_key",
        base_url="https://api.anthropic.com/v1",
        supports_custom_models=True,
        key_hint_ar=(
            "أدخل مفتاح Anthropic API من صفحة «المزوّدون» داخل التطبيق. "
            "(المتغير الاختياري للخادم: ANTHROPIC_API_KEY)"
        ),
        notes_ar=(
            "يتطلب مفتاح Anthropic API واتصالاً بالإنترنت. يمكن استخدام أي اسم نموذج Claude "
            "يدعمه حسابك، ويُرسل الطلب عبر Anthropic Messages API الرسمية."
        ),
    ),
    "deepseek": ProviderSpec(
        id="deepseek",
        title_ar="ديب سيك (DeepSeek)",
        description_ar="مزوّد نماذج لغوية منخفضة التكلفة مع أداء قوي في الاستدلال والبرمجة، ومنها DeepSeek Flash وDeepSeek V4 Pro.",
        models=("deepseek-flash", "deepseek-v4-pro"),
        requires_key=True,
        api_key_attr="deepseek_api_key",
        base_url="https://api.deepseek.com/v1",
        supports_custom_models=True,
        key_hint_ar="أدخل مفتاح DeepSeek من صفحة «المزوّدون» داخل التطبيق. (المتغير الاختياري للخادم: DEEPSEEK_API_KEY)",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key) واتصالاً بالإنترنت. يمكن استخدام أي اسم نموذج يدعمه حسابك.",
    ),
    "grok": ProviderSpec(
        id="grok",
        title_ar="جروك من سبيس إكس (Grok)",
        description_ar=(
            "نماذج Grok من SpaceX Super Intelligence (xAI) للمحادثة والاستدلال "
            "واستدعاء الأدوات عبر واجهة متوافقة مع OpenAI."
        ),
        models=("grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3"),
        requires_key=True,
        api_key_attr="grok_api_key",
        base_url="https://api.grok.com/v1",
        supports_custom_models=True,
        key_hint_ar=(
            "أدخل مفتاح Grok من صفحة «المزوّدون» داخل التطبيق. "
            "(المتغير الاختياري للخادم: GROK_API_KEY أو XAI_API_KEY)"
        ),
        notes_ar=(
            "يتطلب مفتاح واجهة برمجية (API Key) من SpaceX AI واتصالاً بالإنترنت. "
            "يمكن استخدام أي اسم نموذج يدعمه حسابك."
        ),
    ),
    "openrouter": ProviderSpec(
        id="openrouter",
        title_ar="أوبن روتر (OpenRouter)",
        description_ar="بوابة واحدة للوصول إلى نماذج متعددة من مزوّدين مختلفين عبر واجهة متوافقة.",
        models=("openai/gpt-6.3-astra", "anthropic/claude-opus-5.5", "google/gemini-4-neon"),
        requires_key=True,
        api_key_attr="openrouter_api_key",
        base_url="https://openrouter.ai/api/v1",
        supports_custom_models=True,
        key_hint_ar="أدخل مفتاح OpenRouter من صفحة «المزوّدون» داخل التطبيق. (المتغير الاختياري للخادم: OPENROUTER_API_KEY)",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key). الأسعار تقديرية وقد تختلف حسب النموذج. يمكن استخدام أي معرّف نموذج متاح لدى OpenRouter.",
    ),
    "ollama": ProviderSpec(
        id="ollama",
        title_ar="محلي (Ollama / LM Studio)",
        description_ar=(
            "تشغيل نماذج لغوية محلياً على جهازك عبر Ollama أو LM Studio أو أي خادم "
            "متوافق مع OpenAI، دون إرسال البيانات إلى السحابة."
        ),
        models=("llama3.2", "qwen2.5:7b", "mistral"),
        requires_key=False,
        base_url="http://localhost:11434/v1",
        base_url_attr="ollama_base_url",
        supports_base_url=True,
        supports_custom_models=True,
        is_local=True,
        key_hint_ar=(
            "أدخل عنوان الخدمة المحلية (Ollama أو LM Studio) وأضف أسماء النماذج "
            "المتاحة من صفحة «المزوّدون»."
        ),
        notes_ar=(
            "يتطلب تشغيل خادم Ollama أو LM Studio محلياً وتحميل النموذج المطلوب أولاً. "
            "التكلفة صفر."
        ),
    ),
}


def resolve_provider(spec: ProviderSpec) -> ResolvedProvider:
    """يدمج الإعدادات المحفوظة داخل التطبيق مع متغيرات البيئة الاختيارية.

    الأولوية دائماً لما يدخله المستخدم من داخل التطبيق، وتبقى متغيرات البيئة
    مجرد خيار احتياطي لمن يشغّل الخادم بعيداً عن الواجهة.
    """
    from ..config import get_settings
    from ..provider_store import get_provider_override

    if spec.is_demo:
        return ResolvedProvider()

    settings = get_settings()
    override = get_provider_override(spec.id)

    env_key: str | None = None
    if spec.api_key_attr:
        raw_env = getattr(settings, spec.api_key_attr, None)
        env_key = raw_env.strip() if isinstance(raw_env, str) and raw_env.strip() else None
    app_key = override.api_key.strip() if override and override.api_key and override.api_key.strip() else None
    api_key = app_key or env_key
    key_source = "app" if app_key else ("env" if env_key else None)

    base_url = spec.base_url
    if spec.supports_base_url and spec.base_url_attr:
        raw_url = getattr(settings, spec.base_url_attr, None)
        configured_url = raw_url.strip() if isinstance(raw_url, str) and raw_url.strip() else None
        base_url = (override.base_url if override and override.base_url else None) or configured_url or spec.base_url
        if base_url:
            base_url = normalize_local_base_url(base_url)

    custom_models: tuple[str, ...] = ()
    if spec.supports_custom_models and override and override.custom_models:
        custom_models = override.custom_models

    saved_in_app = bool(
        override
        and (
            (spec.requires_key and override.api_key)
            or (spec.supports_base_url and override.base_url)
            or (spec.supports_custom_models and override.custom_models)
        )
    )
    return ResolvedProvider(
        api_key=api_key,
        base_url=base_url,
        key_source=key_source,
        custom_models=custom_models,
        saved_in_app=saved_in_app,
    )


def available_models(spec: ProviderSpec) -> list[str]:
    """قائمة النماذج المتاحة للمزوّد مع النماذج المخصصة المضافة من التطبيق."""
    models = list(spec.models)
    if spec.supports_custom_models:
        resolved = resolve_provider(spec)
        for model in resolved.custom_models:
            if model not in models:
                models.append(model)
    return models


def _mask_key(api_key: str | None) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 4:
        return "•" * 8
    return f"{'•' * 8}{api_key[-4:]}"


def _provider_entry(spec: ProviderSpec) -> dict:
    resolved = resolve_provider(spec)
    if spec.is_demo or not spec.requires_key:
        configured = True
    else:
        configured = bool(resolved.api_key)
    models = list(spec.models)
    for model in resolved.custom_models:
        if model not in models:
            models.append(model)
    return {
        "id": spec.id,
        "title_ar": spec.title_ar,
        "description_ar": spec.description_ar,
        "configured": configured,
        "requires_key": spec.requires_key,
        "is_demo": spec.is_demo,
        "models": models,
        "suggested_models": list(spec.models),
        "key_hint_ar": spec.key_hint_ar or spec.notes_ar,
        "key_source": resolved.key_source,
        "key_masked": _mask_key(resolved.api_key) if spec.requires_key else "",
        "base_url": resolved.base_url or "",
        "custom_models": list(resolved.custom_models),
        "saved_in_app": resolved.saved_in_app,
        "supports_base_url": spec.supports_base_url,
        "supports_custom_models": spec.supports_custom_models,
        "output_limits": output_limits_for(spec.id, models),
    }


def provider_catalog() -> list[dict]:
    return [_provider_entry(spec) for spec in PROVIDERS.values()]


def provider_catalog_item(provider_id: str) -> dict | None:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        return None
    return _provider_entry(spec)


def get_provider(provider_id: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise LLMError(f"مزوّد النموذج «{provider_id}» غير معروف. اختر مزوّداً من القائمة المتاحة.")
    return spec


def get_adapter(provider_id: str, model: str, max_output_tokens: int = 0):
    """يُنشئ المحوّل المناسب؛ يمكن تمرير سقف إخراج مخصّص من إعدادات الوكيل."""
    from .anthropic_adapter import AnthropicAdapter
    from .demo_model import DemoAdapter
    from .openai_adapter import OpenAICompatibleAdapter

    spec = get_provider(provider_id)
    if spec.is_demo:
        if model not in spec.models:
            raise LLMError(
                f"النموذج «{model}» غير متاح لدى المزوّد «{spec.title_ar}». "
                f"النماذج المتاحة: {', '.join(spec.models)}."
            )
        return DemoAdapter()
    if not is_valid_model_name(model):
        raise LLMError(
            f"اسم النموذج «{model}» غير صالح لدى المزوّد «{spec.title_ar}». "
            "أدخل اسم النموذج كما يقدّمه المزوّد دون مسافات."
        )
    if spec.id == "anthropic":
        return AnthropicAdapter(spec, model, max_output_tokens=max_output_tokens)
    return OpenAICompatibleAdapter(spec, model, max_output_tokens=max_output_tokens)
