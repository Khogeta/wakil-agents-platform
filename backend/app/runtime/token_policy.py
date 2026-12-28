"""سياسة ترشيد استهلاك الرموز: سقف إخراج تلقائي قابل للتخصيص لكل مزوّد ونموذج.

السقف حد أقصى للرد الواحد لا يفرض على النموذج توليد رموز إضافية، لكنه يمنع
الحجوزات المفرطة (مثل حجز OpenRouter لعشرات آلاف الرموز في كل طلب) ويحمي
المستخدم من الردود المطوّلة غير المقصودة. يمكن للمستخدم رفعه أو تخفيضه لكل
وكيل، وللنماذج التي تستهلك رموز استدلال داخلية سقف أوسع تلقائياً.
"""
from __future__ import annotations

import re

# السقف التلقائي لرموز الإخراج لكل استدعاء في النماذج السحابية العادية.
DEFAULT_OUTPUT_TOKEN_LIMIT = 4096
# نماذج الاستدلال تستهلك جزءاً من السقف في التفكير الداخلي قبل الإجابة الظاهرة.
REASONING_OUTPUT_TOKEN_LIMIT = 8192
# النماذج المحلية مجانية؛ السقف يمنع الإطالة لكنه يبقى قابلاً للرفع من إعدادات الوكيل.
LOCAL_OUTPUT_TOKEN_LIMIT = 4096
# المحاكي التجريبي لا يستهلك رموز مزوّد حقيقية.
DEMO_OUTPUT_TOKEN_LIMIT = 0

PROVIDER_OUTPUT_TOKEN_LIMITS: dict[str, int] = {
    "openai": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "anthropic": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "deepseek": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "grok": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "openrouter": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "ollama": LOCAL_OUTPUT_TOKEN_LIMIT,
    "demo": DEMO_OUTPUT_TOKEN_LIMIT,
}

# استثناءات صريحة لبعض النماذج المعروفة.
MODEL_OUTPUT_TOKEN_LIMITS: dict[tuple[str, str], int] = {
    ("deepseek", "deepseek-reasoner"): REASONING_OUTPUT_TOKEN_LIMIT,
    ("deepseek", "deepseek-flash"): REASONING_OUTPUT_TOKEN_LIMIT,
    ("deepseek", "deepseek-v4-pro"): REASONING_OUTPUT_TOKEN_LIMIT,
    ("openrouter", "openai/o3-mini"): REASONING_OUTPUT_TOKEN_LIMIT,
}

# أسماء/وسوم نماذج الاستدلال الشائعة مثل deepseek-reasoner وo3-mini وr1 وthinking.
_REASONING_MODEL_PATTERN = re.compile(
    r"(reasoner|reasoning|thinking|qwq|(?:^|[/:_.-])(?:o1|o3|o4|r1)(?:$|[/:_.-]))",
    re.IGNORECASE,
)


def is_reasoning_model(model: str) -> bool:
    return bool(_REASONING_MODEL_PATTERN.search(model or ""))


def output_token_limit(provider_id: str, model: str, requested_limit: int = 0) -> int:
    """يعيد سقف رموز الإخراج لكل استدعاء لهذا المزوّد والنموذج.

    ``requested_limit`` قيمة يضبطها المستخدم في إعدادات الوكيل؛ صفر يعني
    استخدام السقف التلقائي. المحاكي التجريبي لا يطبّق أي سقف (يعيد صفراً).
    """
    if provider_id == "demo":
        return DEMO_OUTPUT_TOKEN_LIMIT
    if requested_limit and requested_limit > 0:
        return int(requested_limit)
    explicit = MODEL_OUTPUT_TOKEN_LIMITS.get((provider_id, model))
    if explicit is not None:
        return explicit
    if is_reasoning_model(model):
        return REASONING_OUTPUT_TOKEN_LIMIT
    return PROVIDER_OUTPUT_TOKEN_LIMITS.get(provider_id, DEFAULT_OUTPUT_TOKEN_LIMIT)


def output_limits_for(provider_id: str, models: list[str] | tuple[str, ...]) -> dict[str, int]:
    """خريطة السقوف التلقائية لكل نموذج متاح لدى المزوّد (للكتالوج والواجهة)."""
    return {model: output_token_limit(provider_id, model) for model in models}


def generation_limit_params(
    provider_id: str,
    model: str,
    requested_limit: int = 0,
) -> tuple[int, dict[str, object]]:
    """يعيد (السقف المطبّق، وسائط ChatOpenAI) لإرسال حد الإخراج بالحقل المناسب لكل مزوّد.

    ChatOpenAI يحوّل ``max_tokens`` إلى ``max_completion_tokens`` في الطلب المرسل،
    وهو ما تقبله OpenAI وGrok. أما OpenRouter وDeepSeek وخدمات Ollama/LM Studio
    المتوافقة فتعمل بموثوقية أكبر مع حقل ``max_tokens`` الصريح عبر ``extra_body``.
    """
    limit = output_token_limit(provider_id, model, requested_limit)
    if limit <= 0:
        return 0, {}
    if provider_id in {"openai", "grok"}:
        return limit, {"max_tokens": limit}
    return limit, {"extra_body": {"max_tokens": limit}}
