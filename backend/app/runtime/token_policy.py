"""سياسة ترشيد استهلاك الرموز: سقف إخراج تلقائي لكل مزوّد ونموذج.

الهدف حماية رصيد المستخدم من الحجوزات المفرطة (مثل حجز OpenRouter لعدد ضخم من
رموز الإخراج في كل طلب) وتقليل تكلفة المهام دون التأثير في جودة الإجابة.
"""
from __future__ import annotations

import re

# سقف رموز الإخراج الافتراضي لكل استدعاء لنماذج المحادثة العادية.
DEFAULT_OUTPUT_TOKEN_LIMIT = 1200
# نماذج الاستدلال تستهلك جزءاً من السقف في التفكير الداخلي قبل الإجابة الظاهرة.
REASONING_OUTPUT_TOKEN_LIMIT = 4096
# النماذج المحلية مجانية لكن سقف أقل يقلّل زمن التوليد ويحدّ من الإطالة.
LOCAL_OUTPUT_TOKEN_LIMIT = 1024
# المحاكي التجريبي لا يستهلك رموز مزوّد حقيقية.
DEMO_OUTPUT_TOKEN_LIMIT = 0

PROVIDER_OUTPUT_TOKEN_LIMITS: dict[str, int] = {
    "openai": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "deepseek": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "groq": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "openrouter": DEFAULT_OUTPUT_TOKEN_LIMIT,
    "ollama": LOCAL_OUTPUT_TOKEN_LIMIT,
    "demo": DEMO_OUTPUT_TOKEN_LIMIT,
}

# استثناءات صريحة لبعض النماذج المعروفة.
MODEL_OUTPUT_TOKEN_LIMITS: dict[tuple[str, str], int] = {
    ("deepseek", "deepseek-reasoner"): REASONING_OUTPUT_TOKEN_LIMIT,
    ("openrouter", "openai/gpt-4.1-mini"): DEFAULT_OUTPUT_TOKEN_LIMIT,
    ("openrouter", "anthropic/claude-3.7-sonnet"): DEFAULT_OUTPUT_TOKEN_LIMIT,
    ("openrouter", "google/gemini-2.0-flash-001"): DEFAULT_OUTPUT_TOKEN_LIMIT,
}

# أسماء/وسوم نماذج الاستدلال الشائعة مثل deepseek-reasoner وo3-mini وr1 وthinking.
_REASONING_MODEL_PATTERN = re.compile(
    r"(reasoner|reasoning|thinking|qwq|(?:^|[/:_.-])(?:o1|o3|o4|r1)(?:$|[/:_.-]))",
    re.IGNORECASE,
)


def is_reasoning_model(model: str) -> bool:
    return bool(_REASONING_MODEL_PATTERN.search(model or ""))


def output_token_limit(provider_id: str, model: str) -> int:
    """يعيد سقف رموز الإخراج لكل استدعاء لهذا المزوّد والنموذج."""
    if provider_id == "demo":
        return DEMO_OUTPUT_TOKEN_LIMIT
    explicit = MODEL_OUTPUT_TOKEN_LIMITS.get((provider_id, model))
    if explicit is not None:
        return explicit
    if is_reasoning_model(model):
        return REASONING_OUTPUT_TOKEN_LIMIT
    return PROVIDER_OUTPUT_TOKEN_LIMITS.get(provider_id, DEFAULT_OUTPUT_TOKEN_LIMIT)


def output_limits_for(provider_id: str, models: list[str] | tuple[str, ...]) -> dict[str, int]:
    """خريطة سقوف الإخراج لكل نموذج متاح لدى المزوّد (للكتالوج والواجهة)."""
    return {model: output_token_limit(provider_id, model) for model in models}


def generation_limit_params(provider_id: str, model: str) -> tuple[int, dict[str, object]]:
    """يعيد (السقف، وسائط ChatOpenAI) لإرسال حد الإخراج بالحقل المناسب لكل مزوّد.

    ChatOpenAI يحوّل ``max_tokens`` إلى ``max_completion_tokens`` في الطلب المرسل،
    وهو ما تقبله OpenAI وGroq. أما OpenRouter وDeepSeek وخدمات Ollama/LM Studio
    المتوافقة فتعمل بموثوقية أكبر مع حقل ``max_tokens`` الصريح عبر ``extra_body``.
    """
    limit = output_token_limit(provider_id, model)
    if limit <= 0:
        return 0, {}
    if provider_id in {"openai", "groq"}:
        return limit, {"max_tokens": limit}
    return limit, {"extra_body": {"max_tokens": limit}}
