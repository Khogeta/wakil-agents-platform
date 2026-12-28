"""تقييم حالات الاختبار: مطابقة الكلمات المفتاحية بعد تطبيع النص العربي."""
from __future__ import annotations

from typing import Any

from ..workflows.text import normalize_arabic


def score_case(
    output: str,
    status: str,
    expected_keywords: list[str],
) -> dict[str, Any]:
    """يحسب نتيجة حالة اختبار واحدة: النجاح، الدرجة، والكلمات المطابقة والمفقودة."""
    keywords = [str(item).strip() for item in expected_keywords if str(item).strip()]
    if status != "completed":
        return {
            "passed": False,
            "score": 0.0,
            "matched_keywords": [],
            "missing_keywords": keywords,
        }
    clean_output = str(output or "").strip()
    if not clean_output:
        return {
            "passed": False,
            "score": 0.0,
            "matched_keywords": [],
            "missing_keywords": keywords,
        }
    if not keywords:
        return {
            "passed": True,
            "score": 100.0,
            "matched_keywords": [],
            "missing_keywords": [],
        }
    normalized_output = normalize_arabic(clean_output)
    matched: list[str] = []
    missing: list[str] = []
    for keyword in keywords:
        normalized_keyword = normalize_arabic(keyword)
        if normalized_keyword and normalized_keyword in normalized_output:
            matched.append(keyword)
        else:
            missing.append(keyword)
    score = round((len(matched) / len(keywords)) * 100, 1)
    return {
        "passed": len(missing) == 0,
        "score": score,
        "matched_keywords": matched,
        "missing_keywords": missing,
    }
