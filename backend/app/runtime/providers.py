"""مزوّدو النماذج اللغوية: كتالوج المزوّدين ومحوّل الاستدعاء الموحّد."""
from __future__ import annotations

from dataclasses import dataclass, field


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
    key_hint_ar: str = ""
    notes_ar: str = ""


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
        description_ar="مزوّد نماذج لغوية سحابية من OpenAI، ومنها عائلة GPT-4.1 وGPT-4o.",
        models=("gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini", "gpt-4o"),
        requires_key=True,
        api_key_attr="openai_api_key",
        key_hint_ar="أضف المتغير OPENAI_API_KEY في ملف ‎.env ثم أعد تشغيل الخادم.",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key) واتصالاً بالإنترنت.",
    ),
    "deepseek": ProviderSpec(
        id="deepseek",
        title_ar="ديب سيك (DeepSeek)",
        description_ar="مزوّد نماذج لغوية منخفضة التكلفة مع أداء قوي في الاستدلال والبرمجة.",
        models=("deepseek-chat", "deepseek-reasoner"),
        requires_key=True,
        api_key_attr="deepseek_api_key",
        base_url="https://api.deepseek.com/v1",
        key_hint_ar="أضف المتغير DEEPSEEK_API_KEY في ملف ‎.env ثم أعد تشغيل الخادم.",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key) واتصالاً بالإنترنت.",
    ),
    "groq": ProviderSpec(
        id="groq",
        title_ar="جروق (Groq)",
        description_ar="استدلال سريع للنماذج المفتوحة مثل عائلة LLaMA عبر منصة Groq السحابية.",
        models=("llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
        requires_key=True,
        api_key_attr="groq_api_key",
        base_url="https://api.groq.com/openai/v1",
        key_hint_ar="أضف المتغير GROQ_API_KEY في ملف ‎.env ثم أعد تشغيل الخادم.",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key) واتصالاً بالإنترنت.",
    ),
    "openrouter": ProviderSpec(
        id="openrouter",
        title_ar="أوبن روتر (OpenRouter)",
        description_ar="بوابة واحدة للوصول إلى نماذج متعددة من مزوّدين مختلفين عبر واجهة متوافقة.",
        models=("openai/gpt-4.1-mini", "anthropic/claude-3.7-sonnet", "google/gemini-2.0-flash-001"),
        requires_key=True,
        api_key_attr="openrouter_api_key",
        base_url="https://openrouter.ai/api/v1",
        key_hint_ar="أضف المتغير OPENROUTER_API_KEY في ملف ‎.env ثم أعد تشغيل الخادم.",
        notes_ar="يتطلب مفتاح واجهة برمجية (API Key). الأسعار تقديرية وقد تختلف حسب النموذج.",
    ),
    "ollama": ProviderSpec(
        id="ollama",
        title_ar="أولاما (Ollama)",
        description_ar="تشغيل نماذج لغوية محلياً على جهازك دون إرسال البيانات إلى السحابة.",
        models=("llama3.2", "qwen2.5:7b", "mistral"),
        requires_key=False,
        base_url_attr="ollama_base_url",
        notes_ar="يتطلب تشغيل خادم Ollama محلياً وتنزيل النموذج المطلوب أولاً. التكلفة صفر.",
    ),
}


def _is_configured(spec: ProviderSpec, settings) -> bool:
    if spec.is_demo:
        return True
    if spec.requires_key:
        if not spec.api_key_attr:
            return False
        return bool(getattr(settings, spec.api_key_attr, None))
    return True


def provider_catalog() -> list[dict]:
    from ..config import get_settings

    settings = get_settings()
    return [
        {
            "id": spec.id,
            "title_ar": spec.title_ar,
            "description_ar": spec.description_ar,
            "configured": _is_configured(spec, settings),
            "requires_key": spec.requires_key,
            "is_demo": spec.is_demo,
            "models": list(spec.models),
            "key_hint_ar": spec.key_hint_ar or spec.notes_ar,
        }
        for spec in PROVIDERS.values()
    ]


def get_provider(provider_id: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise LLMError(f"مزوّد النموذج «{provider_id}» غير معروف. اختر مزوّداً من القائمة المتاحة.")
    return spec


def get_adapter(provider_id: str, model: str):
    from .demo_model import DemoAdapter
    from .openai_adapter import OpenAICompatibleAdapter

    spec = get_provider(provider_id)
    if model not in spec.models:
        raise LLMError(
            f"النموذج «{model}» غير متاح لدى المزوّد «{spec.title_ar}». "
            f"النماذج المتاحة: {', '.join(spec.models)}."
        )
    if spec.is_demo:
        return DemoAdapter()
    return OpenAICompatibleAdapter(spec, model)
