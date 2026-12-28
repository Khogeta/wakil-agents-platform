"""أدوات تطبيع النصوص العربية المشتركة بين تخطيط التدفقات وتقييم الإجابات."""
from __future__ import annotations

import re

_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_DIGIT_MAP = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫×÷−—^٪",
    "01234567890123456789.*/-**%",
)
_FOLD_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ؤ": "و",
        "ئ": "ي",
        "ى": "ي",
        "ة": "ه",
    }
)


def normalize_arabic(text: str) -> str:
    """يحذف التشكيل ويوحّد الألف والياء والتاء المربوطة والأرقام ويصغّر الحروف."""
    value = _DIACRITICS.sub("", str(text or "")).translate(_DIGIT_MAP).translate(_FOLD_MAP)
    return re.sub(r"\s+", " ", value).strip().lower()


def arabic_tokens(text: str) -> list[str]:
    """يعيد كلمات عربية/لاتينية بعد التطبيع لاستخدامها في المطابقة والتخطيط."""
    return re.findall(r"[\u0621-\u064aa-z0-9]+", normalize_arabic(text))


def clip_text(text: str, limit: int) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[:limit].rstrip() + " …"
