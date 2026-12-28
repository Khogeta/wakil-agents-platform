"""جدول تقديرات تكلفة الرموز (لكل مليون رمز) — تقديرات قابلة للتحديث."""
from __future__ import annotations

# (سعر رموز الإدخال، سعر رموز الإخراج) بالدولار الأمريكي لكل مليون رمز.
PRICING_PER_MILLION: dict[tuple[str, str], tuple[float, float]] = {
    ("openai", "gpt-6.3-astra"): (8.00, 40.00),
    ("openai", "gpt-6.2-sol"): (2.00, 10.00),
    ("openai", "gpt-6-luna"): (0.10, 0.50),
    # نماذج سابقة تبقى تقديراتها متاحة للوكلاء المحفوظين بأسمائها القديمة.
    ("openai", "gpt-4.1-mini"): (0.40, 1.60),
    ("openai", "gpt-4.1"): (2.00, 8.00),
    ("openai", "gpt-4o-mini"): (0.15, 0.60),
    ("openai", "gpt-4o"): (2.50, 10.00),
    ("anthropic", "claude-opus-5.5"): (4.00, 20.00),
    ("anthropic", "claude-sonnet-5.5"): (3.00, 15.00),
    ("anthropic", "claude-haiku-5.5"): (1.00, 5.00),
    ("anthropic", "claude-opus-4-1"): (15.00, 75.00),
    ("anthropic", "claude-sonnet-4-5"): (3.00, 15.00),
    ("anthropic", "claude-haiku-4-5"): (1.00, 5.00),
    ("deepseek", "deepseek-flash"): (0.30, 1.20),
    ("deepseek", "deepseek-v4-pro"): (1.32, 3.96),
    ("deepseek", "deepseek-chat"): (0.27, 1.10),
    ("deepseek", "deepseek-reasoner"): (0.55, 2.19),
    ("grok", "grok-4.7"): (2.00, 6.00),
    ("grok", "grok-4.6"): (2.00, 6.00),
    ("grok", "grok-4.5"): (2.00, 6.00),
    ("grok", "grok-4.3"): (1.25, 2.50),
    ("openrouter", "openai/gpt-6.3-astra"): (8.00, 40.00),
    ("openrouter", "anthropic/claude-opus-5.5"): (4.00, 20.00),
    ("openrouter", "google/gemini-4-neon"): (3.00, 15.00),
    ("openrouter", "openai/gpt-4.1-mini"): (0.40, 1.60),
    ("openrouter", "anthropic/claude-3.7-sonnet"): (3.00, 15.00),
    ("openrouter", "google/gemini-2.0-flash-001"): (0.10, 0.40),
    ("ollama", "llama3.2"): (0.0, 0.0),
    ("ollama", "qwen2.5:7b"): (0.0, 0.0),
    ("ollama", "mistral"): (0.0, 0.0),
    ("demo", "demo-agent"): (0.0, 0.0),
}


def estimate_cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICING_PER_MILLION.get((provider, model), (0.0, 0.0))
    return round((input_tokens / 1_000_000) * input_price + (output_tokens / 1_000_000) * output_price, 8)
