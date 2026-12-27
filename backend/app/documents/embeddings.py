"""تضمينات محلية حتمية تعمل دون اتصال أو مفاتيح خارجية.

نستخدم تجزئة الميزات (feature hashing) على كلمات عربية مُطبَّعة بعد إزالة التشكيل
وتوحيد الحروف واختزال لواحق شائعة، مع ثلاثيات الأحرف والثنائيات المتجاورة، ثم
نطبّع المتجه إلى طول واحد ليعمل التشابه الجيبي (Cosine) مباشرة. النتيجة ثابتة
مهما كان الجهاز أو التشغيل، ولا تغادر البيانات جهاز المستخدم.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter

EMBEDDING_MODEL = "wakil-hash-384-v1"
EMBEDDING_DIMENSIONS = 384

_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_FOLD_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ؤ": "و",
        "ئ": "ي",
        "ى": "ي",
        "ة": "ه",
        "گ": "ك",
        "پ": "ب",
        "چ": "ج",
        "ژ": "ز",
        "ڤ": "ف",
    }
)

_STOPWORDS = {
    # عربية شائعة لا تحمل معنى موضوعياً
    "ما", "ماهي", "ماهو", "هي", "هو", "هم", "هن", "من", "في", "علي", "الي", "مع", "هل",
    "كيف", "لماذا", "متي", "اين", "اي", "ايها", "هذا", "هذه", "ذلك", "تلك", "التي",
    "الذي", "الذين", "اللذين", "او", "و", "ثم", "ان", "انها", "انه", "لان", "لكن",
    "حول", "بشان", "خلال", "عند", "بعد", "قبل", "كل", "بعض", "غير", "كما", "حيث",
    "اذا", "لم", "لن", "قد", "كان", "كانت", "يكون", "تكون", "هناك", "هنا", "فيه",
    "فيها", "منه", "منها", "اليه", "اليها", "علية", "عليها", "لي", "لك", "له",
    "لها", "بنا", "بكم", "عن", "على", "الى", "حتي", "دون", "ضد", "بين", "امام",
    "خلف", "فوق", "تحت", "نحن", "انا", "انت", "انتم", "اريد", "اود", "رجاء",
    "اعطني", "اشرح", "لخص", "اذكر", "وضح", "بين", "مختصر", "مختصرة", "عام", "سنه",
    # إنجليزية شائعة
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have",
    "has", "had", "not", "but", "you", "your", "our", "can", "will", "what", "which",
    "who", "how", "when", "where", "why", "of", "to", "in", "on", "at", "by", "is",
}

_SYNONYMS = {
    "اسعار": "سعر",
    "تسعير": "سعر",
    "خصوم": "خصم",
    "خصومات": "خصم",
    "مخاطر": "خطر",
    "مخاطره": "خطر",
    "توصيات": "توصيه",
    "اهداف": "هدف",
    "عملاء": "عميل",
    "زبائن": "عميل",
    "موظفين": "موظف",
    "الموظفين": "موظف",
}


def normalize_arabic(text: str) -> str:
    """تطبيع عربي موحّد للبحث: NFKC، حذف التشكيل والتطويل، توحيد الحروف والأرقام."""
    value = unicodedata.normalize("NFKC", text or "")
    value = _DIACRITICS.sub("", value)
    value = value.translate(_DIGIT_MAP).translate(_FOLD_MAP)
    return re.sub(r"\s+", " ", value).strip().lower()


def _stem(token: str) -> str:
    for prefix in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if len(token) > len(prefix) + 2 and token.startswith(prefix):
            token = token[len(prefix):]
            break
    if len(token) > 4 and token.endswith("ات"):
        token = token[:-2]
    elif len(token) > 4 and token.endswith(("ون", "ين")):
        token = token[:-2]
    elif len(token) > 3 and token.endswith("ه"):
        token = token[:-1]
    return _SYNONYMS.get(token, token)


def tokenize(text: str) -> list[str]:
    normalized = normalize_arabic(text)
    tokens: list[str] = []
    for raw in re.findall(r"[\u0621-\u064aa-z0-9]+", normalized):
        if raw in _STOPWORDS or len(raw) < 2:
            continue
        stem = _stem(raw)
        if len(stem) < 2 or stem in _STOPWORDS:
            continue
        tokens.append(stem)
    return tokens


def _feature_signature(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    index = value % EMBEDDING_DIMENSIONS
    sign = 1.0 if (value >> 63) & 1 else -1.0
    return index, sign


def embed_text(text: str) -> list[float]:
    """يحوّل نصاً إلى متجه تطبيعي ثابت الأبعاد يمثّل محتواه الدلالي/المعجمي."""
    tokens = tokenize(text)
    vector = [0.0] * EMBEDDING_DIMENSIONS
    if not tokens:
        return vector

    features: Counter[str] = Counter()
    for token in tokens:
        features[f"w:{token}"] += 1.0
        if len(token) >= 4:
            for position in range(len(token) - 2):
                features[f"c:{token[position:position + 3]}"] += 0.22
    for left, right in zip(tokens, tokens[1:]):
        features[f"b:{left}_{right}"] += 0.55

    for feature, weight in features.items():
        # إخماض لوغاريتمي لتكرار الميزة كي لا تهيمن الكلمات المتكررة على المتجه.
        value = 1.0 + math.log(weight) if weight >= 1.0 else weight
        index, sign = _feature_signature(feature)
        vector[index] += sign * value

    norm = math.sqrt(sum(component * component for component in vector))
    if norm == 0:
        return vector
    return [round(component / norm, 6) for component in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right))
