"""محاكٍ تجريبي محلي للنموذج اللغوي: تخطيط عربي، استدعاء أدوات حقيقية، وصياغة من النتائج.

هذا المحاكي ليس نموذجاً لغوياً كبيراً؛ إنه بديل محلي شفاف يجعل المنصة قابلة للتجربة
دون مفاتيح خارجية. عند إضافة مفتاح مزوّد حقيقي يستخدم المحرّك النموذج الفعلي بدلاً منه.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from typing import Any

from .providers import LLMResponse, ToolCall

TOOL_TITLES = {
    "calculator": "الآلة الحاسبة",
    "database_lookup": "البحث في قاعدة البيانات",
    "file_reader": "قارئ الملفات",
    "file_create": "إنشاء ملف",
    "file_edit": "تعديل ملف",
    "document_search": "البحث في المستندات",
    "screen_capture": "التقاط الشاشة",
}

_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫×÷−—^٪", "01234567890123456789.*/-**%")
_FOLD_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ؤ": "و", "ئ": "ي", "ى": "ي", "ة": "ه"})

_FILE_KEYWORDS = (
    "ملف", "ملفات", "مستند", "مستندات", "وثيقه", "وثائق", "سياسه", "سياسات", "دليل",
    "لائحه", "اقرا", "اقرئ", "افتح", "لخص", "تلخيص", "تقرير", "تقارير", "ما هي", "ما هو",
)
_HR_FILE_KEYWORDS = ("اجازه", "اجازات", "حضور", "عمل مرن", "موارد بشريه", "اعتراض", "سياسه الموارد")
_PRICING_FILE_KEYWORDS = (
    "تسعير", "اسعار", "سعر", "باقه", "باقات", "خصم", "خصومات", "اشتراك", "اشتراكات",
    "تجديد", "رسوم التنفيذ", "سياسه التسعير",
)
_COMPANY_KEYWORDS = ("نظره عامه", "من نحن", "رساله", "قيم الشركه", "تاسست", "اهداف 2026", "عن الشركه")
_SALES_REPORT_KEYWORDS = ("تقرير المبيعات", "تقرير سنوي", "تقرير الاداء", "تقرير الاداء السنوي")
_DOC_SEARCH_KEYWORDS = (
    "مستند", "مرفق", "مرفوع", "بحث دلالي", "استرجاع", "استرجع", "اقتباس", "اقتباسات",
    "وثيقه", "وثائق", "فهرس", "المصادر",
)
_SCREEN_CAPTURE_KEYWORDS = (
    "لقطه شاشه", "لقطه للشاشه", "لقطه من الشاشه", "صوره الشاشه", "صوره للشاشه",
    "صوره من الشاشه", "التقط الشاشه", "التقط لقطه", "خذ لقطه", "شوف الشاشه",
    "انظر الي الشاشه", "screenshot", "screen capture", "capture screen", "screen shot",
)

_PATH_PART = r"[A-Za-z0-9_\u0600-\u06FF./\\-]+\.[A-Za-z0-9]{1,10}"
_FILE_REFERENCE = re.compile(
    rf"ملف(?:\s+(?:جديد|جديدة|المعرفة))?\s*[:：]?\s*[\"«“']?(?P<path>{_PATH_PART})[\"»”']?"
)
_ANY_PATH = re.compile(rf"[\"«“']?(?P<path>{_PATH_PART})[\"»”']?")
_QUOTED_TEXT = re.compile(r"«([^»]*)»|“([^”]*)”|\"([^\"\n]*)\"")
_CREATE_CONTENT_KEYWORD = re.compile(
    r"^\s*(?:[:：،,.\-—]\s*)*(?:الجديد\s+)?(?:الذي\s+)?(?:"
    r"(?:يحتوي|يحتوى)(?:\s+على)?(?:\s+(?:النص|المحتوى))?"
    r"|محتواه|محتوى\s+الملف|بالمحتوى|بالنص|نصه|النص\s+التالي"
    r")\s*(?:التالي|التالية)?\s*[:：]?\s*",
    re.IGNORECASE | re.DOTALL,
)

_DB_SALES_KEYWORDS = ("مبيعات", "ايراد", "ايرادات", "ربح", "ربحيه", "وحدات", "هدف", "اهداف", "تحقيق", "نمو", "منتج", "منتجات", "منطقه", "مناطق", "الربع")
_DB_CUSTOMER_KEYWORDS = ("عميل", "عملاء", "زبون", "زبائن", "مشترك")
_DB_EMPLOYEE_KEYWORDS = ("موظف", "موظفين", "رواتب", "راتب", "اقسام", "قسم")

_STOPWORDS = {
    "ما", "هي", "هو", "من", "في", "علي", "الي", "مع", "هل", "كيف", "لخص", "اشرح", "اذكر",
    "اريد", "اود", "ان", "هذا", "هذه", "ذلك", "التي", "الذي", "تقرير", "مختصر", "مختصره",
    "ملف", "اقرا", "افتح", "سياسه", "داخل", "حول", "بشان", "و", "او", "ثم", "لدينا", "اعطني",
    "بين", "خلال", "عام", "سنه", "الشركه", "شركه", "لي", "عن", "ماهي", "ماهو", "اريد", "رجاء",
}
_SYNONYMS = {
    "اسعار": "سعر", "تسعير": "سعر", "خصوم": "خصم", "مخاطر": "مخاطر", "مخاطره": "مخاطر",
    "توصيات": "توصيه", "توصيه": "توصيه", "اهداف": "هدف", "عملاء": "عميل", "زبائن": "عميل",
}
_COLUMN_LABELS = {
    "month": "الشهر", "month_name": "الشهر", "quarter": "الربع", "region": "المنطقة",
    "product": "المنتج", "revenue": "الإيرادات (ريال)", "units": "الوحدات",
    "target": "الهدف (ريال)", "name": "الاسم", "segment": "الشريحة", "joined_date": "تاريخ الانضمام",
    "lifetime_value": "القيمة الشرائية (ريال)", "active": "نشط", "department": "القسم",
    "role": "المسمى الوظيفي", "hire_date": "تاريخ التعيين", "salary": "الراتب (ريال)",
    "performance_score": "مؤشر الأداء", "customers_count": "عدد العملاء", "total_lifetime_value": "إجمالي القيمة الشرائية (ريال)",
    "active_customers": "العملاء النشطون", "employees_count": "عدد الموظفين", "avg_salary": "متوسط الراتب (ريال)",
    "avg_performance": "متوسط مؤشر الأداء",
}


def _fold(text: str) -> str:
    text = _DIACRITICS.sub("", text).translate(_DIGIT_MAP).translate(_FOLD_MAP)
    return re.sub(r"\s+", " ", text).strip().lower()


def _norm_ar(text: str) -> str:
    """تطبيع عربي للمطابقة: يحذف التشكيل ويوحّد الألف والياء والتاء المربوطة."""
    return _fold(text)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\u0621-\u064aa-z0-9]+", _norm_ar(text))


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


def _query_tokens(text: str) -> set[str]:
    result: set[str] = set()
    for raw in _tokens(text):
        stem = _stem(raw)
        if raw in _STOPWORDS or stem in _STOPWORDS or len(stem) < 2:
            continue
        result.add(stem)
    return result


def _fmt(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    return f"{number:,.2f}".rstrip("0").rstrip(".")


def _cell(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "نعم" if value else "لا"
    if isinstance(value, float):
        return _fmt(value)
    return str(value).replace("|", "\\|").replace("\n", " ")


# ------------------------------ تخطيط المهمة ------------------------------


def _word_percent_expression(folded: str) -> str | None:
    patterns = (
        r"(\d+(?:\.\d+)?)\s*%\s*(?:خصم\s*)?(?:علي|على|من)\s*(?:مبلغ|قيمه|اجمالي|سعر)?\s*(\d+(?:\.\d+)?)",
        r"(?:خصم|نسبه)\s*(?:قدره|قيمتها)?\s*(\d+(?:\.\d+)?)\s*%\s*(?:علي|على|من)\s*(?:مبلغ|قيمه|اجمالي|سعر)?\s*(\d+(?:\.\d+)?)",
    )
    for pattern in patterns:
        match = re.search(pattern, folded)
        if match:
            percent, amount = match.group(1), match.group(2)
            return f"{amount} * {percent} / 100"
    return None


def _arithmetic_expression(folded: str) -> str | None:
    candidates = re.findall(r"[0-9()+\-*/^.\s]+", folded)
    for candidate in candidates:
        expr = re.sub(r"[.\s]+$", "", candidate.strip())
        if not expr or not re.search(r"\d", expr):
            continue
        if re.fullmatch(r"[0-9.\s()]+", expr):
            continue
        has_binary = re.search(r"\d\s*[+\-*/^]\s*[\d(]", expr) or re.search(r"\)\s*[+\-*/^]", expr) or re.search(r"[+\-*/^]\s*\(", expr)
        if not has_binary:
            continue
        # تجاهل التواريخ البسيطة مثل 2025-01
        if re.fullmatch(r"\d{4}-\d{2}", expr):
            continue
        return expr
    return None


def _detect_file(folded: str) -> str | None:
    for explicit in ("hr_policy", "pricing_guide", "sales_report_2025", "company_overview"):
        if explicit in folded:
            return f"{explicit}.md"
    doc_intent = any(word in folded for word in _FILE_KEYWORDS)
    hr = any(word in folded for word in _HR_FILE_KEYWORDS)
    pricing = any(word in folded for word in _PRICING_FILE_KEYWORDS)
    company = any(word in folded for word in _COMPANY_KEYWORDS)
    sales_doc = any(word in folded for word in _SALES_REPORT_KEYWORDS) or (
        "مبيعات" in folded and any(word in folded for word in ("تقرير", "لخص", "اقرا", "ملف", "تقارير"))
    )
    if hr:
        return "hr_policy.md"
    if pricing:
        return "pricing_guide.md"
    if sales_doc:
        return "sales_report_2025.md"
    if company:
        return "company_overview.md"
    if doc_intent and "موارد بشريه" in folded:
        return "hr_policy.md"
    return None


def _quarter(folded: str) -> int | None:
    if "الربع" not in folded:
        return None
    for word, number in (("الاول", 1), ("الثاني", 2), ("الثالث", 3), ("الرابع", 4)):
        if word in folded:
            return number
    return None


def _sales_queries(folded: str) -> list[str]:
    quarter = _quarter(folded)
    where = f" WHERE quarter = {quarter}" if quarter else ""
    wants_product = any(word in folded for word in ("منتج", "منتجات", "المنتجات"))
    wants_region = any(word in folded for word in ("منطقه", "مناطق", "المناطق"))
    monthly_terms = any(word in folded for word in ("شهر", "شهري", "الاشهر", "الربع"))
    queries: list[str] = []
    if not wants_product and not wants_region or monthly_terms:
        queries.append(
            "SELECT month, month_name, ROUND(SUM(revenue), 2) AS revenue, SUM(units) AS units, "
            f"ROUND(SUM(target), 2) AS target FROM sales{where} GROUP BY month, month_name ORDER BY month"
        )
    if wants_product:
        queries.append(
            "SELECT product, ROUND(SUM(revenue), 2) AS revenue, SUM(units) AS units "
            f"FROM sales{where} GROUP BY product ORDER BY revenue DESC"
        )
    if wants_region:
        queries.append(
            "SELECT region, ROUND(SUM(revenue), 2) AS revenue, SUM(units) AS units "
            f"FROM sales{where} GROUP BY region ORDER BY revenue DESC"
        )
    return queries


def _extract_file_reference(text: str) -> tuple[str, int, int] | None:
    """يستخرج أول مسار ملف بامتداد من النص مع موضعه في النص الأصلي."""
    match = _FILE_REFERENCE.search(text) or _ANY_PATH.search(text)
    if not match:
        return None
    path = match.group("path").replace("\\", "/")
    return path, match.start("path"), match.end("path")


def _strip_wrapping_quotes(text: str) -> str:
    value = text.strip()
    if len(value) >= 2:
        pairs = {"«": "»", "“": "”", '"': '"'}
        if pairs.get(value[0]) == value[-1]:
            return value[1:-1].strip()
    return value


def _file_action_plan(query: str, folded: str) -> list[dict[str, Any]] | None:
    """يخطّط إنشاء ملف أو تعديله لأوامر عربية صريحة في الوضع التجريبي."""
    reference = _extract_file_reference(query)
    if reference is None:
        return None
    path, path_start, path_end = reference

    create_verbs = ("انشي", "انشا", "انشاء", "اكتب", "سوي")
    edit_verbs = ("استبدل", "عدل", "غير", "احذف")
    if any(verb in folded for verb in create_verbs):
        remainder = query[path_end:]
        keyword = _CREATE_CONTENT_KEYWORD.search(remainder)
        if keyword:
            content = remainder[keyword.end():]
        else:
            content = re.sub(r"^[\s:：،,.\-—]+", "", remainder)
            if _fold(content).strip(" .؟?!") in {"", "فارغ", "فارغا", "فارغه"}:
                content = ""
        content = _strip_wrapping_quotes(content)
        return [
            {
                "name": "file_create",
                "arguments": {"path": path, "content": content.strip()},
            }
        ]

    if any(verb in folded for verb in edit_verbs):
        quoted: list[str] = []
        for match in _QUOTED_TEXT.finditer(query):
            if match.start() < path_end and match.end() > path_start:
                continue
            value = next(group for group in match.groups() if group is not None)
            if value.strip().replace("\\", "/") == path:
                continue
            quoted.append(value)
        deletion = "احذف" in folded
        if len(quoted) >= 2:
            old_text, new_text = quoted[0], quoted[1]
        elif len(quoted) == 1 and deletion:
            old_text, new_text = quoted[0], ""
        else:
            return []
        if not old_text:
            return []
        return [
            {
                "name": "file_edit",
                "arguments": {
                    "path": path,
                    "old_text": old_text,
                    "new_text": new_text,
                    "replace_all": False,
                },
            }
        ]
    return None


def _plan(query: str) -> list[dict[str, Any]]:
    """يعيد قائمة استدعاءات الأدوات المرشحة مع وسائطها دون النظر إلى الأدوات المفعّلة."""
    folded = _fold(query)
    specs: list[dict[str, Any]] = []

    file_action = _file_action_plan(query, folded)
    if file_action is not None:
        return file_action

    if any(phrase in folded for phrase in _SCREEN_CAPTURE_KEYWORDS):
        monitor = "primary"
        if any(phrase in folded for phrase in ("جميع الشاشات", "كل الشاشات", "all screens", "all monitors")):
            monitor = "all"
        else:
            number = re.search(r"(?:الشاشه|شاشه|monitor|screen)\s*(?:رقم\s*)?([0-9]+)", folded)
            if number:
                monitor = number.group(1)
        specs.append(
            {"name": "screen_capture", "arguments": {"monitor": monitor, "delay_ms": 0}}
        )

    percent_expr = _word_percent_expression(folded)
    math_expr = percent_expr or _arithmetic_expression(folded)
    if math_expr:
        specs.append({"name": "calculator", "arguments": {"expression": math_expr}})

    file_path = _detect_file(folded)
    doc_search_intent = any(word in folded for word in _DOC_SEARCH_KEYWORDS)
    if doc_search_intent:
        # عندما يطلب المستخدم البحث في المستندات المرفوعة صراحةً نعطيها الأولوية
        # بدلاً من قارئ ملفات المعرفة المدمجة.
        specs.append(
            {
                "name": "document_search",
                "arguments": {"query": query.strip()[:1000], "top_k": 4},
            }
        )
    elif file_path:
        specs.append({"name": "file_reader", "arguments": {"path": file_path, "max_chars": 5000}})

    sales_mentioned = any(word in folded for word in _DB_SALES_KEYWORDS)
    customers_mentioned = any(word in folded for word in _DB_CUSTOMER_KEYWORDS)
    employees_mentioned = any(word in folded for word in _DB_EMPLOYEE_KEYWORDS)
    generic_performance = "اداء" in folded and not (customers_mentioned or employees_mentioned)

    sales_intent = (sales_mentioned or generic_performance) and not (customers_mentioned or employees_mentioned)
    customer_intent = customers_mentioned and not sales_mentioned
    employee_intent = employees_mentioned and file_path != "hr_policy.md" and not any(
        word in folded for word in ("سياسه", "لائحه", "اجازه", "اجازات")
    )

    if sales_intent:
        for sql in _sales_queries(folded)[:2]:
            specs.append({"name": "database_lookup", "arguments": {"query": sql, "limit": 50}})
    elif customer_intent:
        specs.append({
            "name": "database_lookup",
            "arguments": {
                "query": "SELECT segment, COUNT(*) AS customers_count, ROUND(SUM(lifetime_value), 2) AS total_lifetime_value, "
                         "SUM(active) AS active_customers FROM customers GROUP BY segment ORDER BY total_lifetime_value DESC",
                "limit": 25,
            },
        })
        specs.append({
            "name": "database_lookup",
            "arguments": {
                "query": "SELECT name, segment, region, lifetime_value, active FROM customers ORDER BY lifetime_value DESC",
                "limit": 5,
            },
        })
    elif employee_intent:
        specs.append({
            "name": "database_lookup",
            "arguments": {
                "query": "SELECT department, COUNT(*) AS employees_count, ROUND(AVG(salary), 2) AS avg_salary, "
                         "ROUND(AVG(performance_score), 2) AS avg_performance FROM employees GROUP BY department ORDER BY avg_salary DESC",
                "limit": 25,
            },
        })
        specs.append({
            "name": "database_lookup",
            "arguments": {
                "query": "SELECT name, department, role, performance_score FROM employees ORDER BY performance_score DESC",
                "limit": 5,
            },
        })
    return specs


def _call_id(name: str, args: dict[str, Any], index: int) -> str:
    digest = hashlib.sha1(json.dumps(args, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:8]
    return f"call_demo_{name}_{index}_{digest}"


# ------------------------------ صياغة الإجابات ------------------------------


def _direct_answer(query: str, available: list[str], missing: list[str]) -> str:
    folded = _fold(query).strip(" ؟?!.،")
    if missing:
        titles = "، ".join(TOOL_TITLES.get(name, name) for name in missing)
        return (
            f"هذه المهمة تحتاج إلى: **{titles}**، لكن هذه الأدوات غير مفعّلة للوكيل الحالي.\n\n"
            "يمكنك تفعيلها من صفحة **الوكلاء** عبر تعديل إعدادات الوكيل، ثم إعادة المحاولة."
        )
    if folded in {"مرحبا", "اهلا", "اهلا بك", "السلام عليكم", "هلا", "صباح الخير", "مساء الخير"}:
        greeting = "وعليكم السلام" if "السلام" in folded else "أهلاً بك"
        return f"{greeting}! أنا وكيلك في منصة «وكيل». أخبرني بالمهمة التي تريد إنجازها وسأستخدم الأدوات المفعّلة عند الحاجة."
    if any(word in folded for word in ("ما الذي تستطيع", "ماذا تستطيع", "قدراتك", "ماذا يمكنك", "مساعدة", "كيف تعمل")):
        if not available:
            return "لم تُفعَّل أي أدوات لهذا الوكيل بعد. فعّل أداة واحدة على الأقل من إعدادات الوكيل لتتمكن من تنفيذ المهام."
        lines = "\n".join(f"- **{TOOL_TITLES.get(name, name)}**: {_tool_summary(name)}" for name in available)
        return f"أعمل حالياً في الوضع التجريبي المحلي. هذه الأدوات المفعّلة لهذا الوكيل:\n\n{lines}"
    if not available:
        return (
            "لا أستطيع إنجاز هذه المهمة في الوضع التجريبي لأن الوكيل الحالي لا يملك أدوات مفعّلة.\n\n"
            "الوضع التجريبي لا يولّد إجابات عامة من تلقاء نفسه؛ بل يخطّط المهمة، يستدعي الأدوات المصرّح بها، "
            "ثم يصوغ الإجابة من نتائجها الفعلية. فعّل أداة من إعدادات الوكيل أو أضف مفتاح مزوّد نموذج لغوي حقيقي."
        )
    lines = "\n".join(f"- **{TOOL_TITLES.get(name, name)}**" for name in available)
    return (
        "لم أتمكن من مطابقة هذه المهمة مع أداة مفعّلة في الوضع التجريبي المحلي.\n\n"
        f"الأدوات المتاحة لهذا الوكيل الآن:\n{lines}\n\n"
        "جرّب مهمة واضحة مثل: «لخّص سياسة الإجازات السنوية»، أو «حلّل أداء المبيعات الشهرية لعام 2025»، "
        "أو «احسب قيمة خصم 15% على مبلغ 2400 ريال». وللمهام المفتوحة والأكثر تعقيداً، أضف مفتاح مزوّد نموذج لغوي حقيقي."
    )


def _tool_summary(name: str) -> str:
    return {
        "calculator": "إجراء عمليات حسابية دقيقة وآمنة.",
        "database_lookup": "الاستعلام من بيانات المبيعات والعملاء والموظفين قراءةً فقط.",
        "file_reader": "قراءة السياسات والأدلة والتقارير المصرّح بها داخل المنصة.",
        "file_create": "إنشاء ملف نصي جديد داخل مجلد المعرفة بموافقة بشرية.",
        "file_edit": "تعديل ملف موجود داخل مجلد المعرفة بموافقة بشرية ونسخة احتياطية.",
        "document_search": "بحث دلالي في المستندات المرفوعة (PDF و CSV) مع مراجع للمصادر.",
        "screen_capture": "التقاط صورة حقيقية للشاشة (الرئيسية أو شاشة محددة أو جميع الشاشات) وإرسالها للنموذج للتحليل البصري.",
    }.get(name, "")


def _compose_calculator(data: dict[str, Any]) -> str:
    expression = _cell(data.get("expression", ""))
    result = _fmt(data.get("result"))
    return (
        "### النتيجة الحسابية\n"
        f"- **العملية:** `{expression}`\n"
        f"- **الناتج:** **{result}**\n\n"
        "> نُفِّذ الحساب محلياً عبر أداة الآلة الحاسبة بتقييم آمن للعبارة، دون أي تنفيذ برمجي."
    )


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(cell) for cell in row) + " |")
    return "\n".join(lines)


def _compose_sales_months(rows: list[dict[str, Any]]) -> str:
    rows = sorted(rows, key=lambda r: str(r.get("month", "")))
    total_revenue = sum(float(r.get("revenue") or 0) for r in rows)
    total_target = sum(float(r.get("target") or 0) for r in rows)
    total_units = sum(float(r.get("units") or 0) for r in rows)
    attainment = (total_revenue / total_target * 100) if total_target else 0.0
    best = max(rows, key=lambda r: float(r.get("revenue") or 0))
    weakest = min(rows, key=lambda r: float(r.get("revenue") or 0))
    beats = sum(1 for r in rows if float(r.get("revenue") or 0) >= float(r.get("target") or 0))

    bullets = [
        f"- **إجمالي الإيرادات:** {_fmt(total_revenue)} ريال.",
        f"- **إجمالي الهدف:** {_fmt(total_target)} ريال، بنسبة تحقيق **{attainment:.1f}%**.",
        f"- **إجمالي الوحدات المبيعة:** {_fmt(total_units)} وحدة.",
        f"- **أفضل شهر:** {best.get('month_name', best.get('month'))} بإيرادات {_fmt(best.get('revenue'))} ريال.",
        f"- **أضعف شهر:** {weakest.get('month_name', weakest.get('month'))} بإيرادات {_fmt(weakest.get('revenue'))} ريال.",
        f"- **الأشهر التي حققت الهدف أو تجاوزته:** {beats} من {len(rows)}.",
    ]
    if len(rows) > 1:
        first_revenue = float(rows[0].get("revenue") or 0)
        last_revenue = float(rows[-1].get("revenue") or 0)
        if first_revenue:
            growth = (last_revenue - first_revenue) / first_revenue * 100
            direction = "نمو" if growth >= 0 else "انخفاض"
            bullets.append(
                f"- **{direction} آخر فترة مقارنة بأول فترة في النتائج:** {abs(growth):.1f}%."
            )
    table_rows = []
    for row in rows:
        revenue = float(row.get("revenue") or 0)
        target = float(row.get("target") or 0)
        rate = f"{(revenue / target * 100):.1f}%" if target else "—"
        table_rows.append([row.get("month_name", row.get("month")), _fmt(revenue), _fmt(row.get("units")), _fmt(target), rate])
    table = _markdown_table(["الشهر", "الإيرادات (ريال)", "الوحدات", "الهدف (ريال)", "نسبة التحقيق"], table_rows)
    return "### أبرز نتائج أداء المبيعات\n" + "\n".join(bullets) + "\n\n" + table


def _compose_grouped_sales(rows: list[dict[str, Any]], name_col: str, title: str) -> str:
    total = sum(float(r.get("revenue") or 0) for r in rows)
    top = max(rows, key=lambda r: float(r.get("revenue") or 0))
    top_share = (float(top.get("revenue") or 0) / total * 100) if total else 0.0
    table_rows = []
    for row in rows:
        revenue = float(row.get("revenue") or 0)
        share = (revenue / total * 100) if total else 0.0
        table_rows.append([row.get(name_col), _fmt(revenue), _fmt(row.get("units")), f"{share:.1f}%"])
    label = "المنتج" if name_col == "product" else "المنطقة"
    table = _markdown_table([label, "الإيرادات (ريال)", "الوحدات", "الحصة من الإيرادات"], table_rows)
    return (
        f"### {title}\n"
        f"- **إجمالي الإيرادات:** {_fmt(total)} ريال.\n"
        f"- **الأعلى تحقيقاً:** {top.get(name_col)} بإيرادات {_fmt(top.get('revenue'))} ريال، "
        f"بحصة **{top_share:.1f}%**.\n\n{table}"
    )


def _compose_customers_segments(rows: list[dict[str, Any]]) -> str:
    total_customers = sum(int(r.get("customers_count") or 0) for r in rows)
    total_active = sum(int(r.get("active_customers") or 0) for r in rows)
    table_rows = [
        [r.get("segment"), _fmt(r.get("customers_count")), _fmt(r.get("active_customers")), _fmt(r.get("total_lifetime_value"))]
        for r in rows
    ]
    return (
        "### توزيع العملاء حسب الشريحة\n"
        f"- **إجمالي العملاء:** {_fmt(total_customers)}، منهم **{_fmt(total_active)}** عميلاً نشطاً.\n\n"
        + _markdown_table(["الشريحة", "عدد العملاء", "العملاء النشطون", "إجمالي القيمة الشرائية (ريال)"], table_rows)
    )


def _compose_top_customers(rows: list[dict[str, Any]]) -> str:
    lines = ["### أبرز العملاء حسب القيمة الشرائية"]
    for index, row in enumerate(rows, start=1):
        status = "نشط" if row.get("active") else "غير نشط"
        lines.append(
            f"{index}. **{row.get('name')}** — {row.get('segment')}، {row.get('region')} — "
            f"{_fmt(row.get('lifetime_value'))} ريال ({status})"
        )
    return "\n".join(lines)


def _compose_employees_departments(rows: list[dict[str, Any]]) -> str:
    table_rows = [
        [r.get("department"), _fmt(r.get("employees_count")), _fmt(r.get("avg_salary")), _fmt(r.get("avg_performance"))]
        for r in rows
    ]
    total = sum(int(r.get("employees_count") or 0) for r in rows)
    return (
        "### توزيع الموظفين حسب القسم\n"
        f"- **إجمالي الموظفين:** {_fmt(total)}.\n\n"
        + _markdown_table(["القسم", "عدد الموظفين", "متوسط الراتب (ريال)", "متوسط مؤشر الأداء"], table_rows)
    )


def _compose_top_employees(rows: list[dict[str, Any]]) -> str:
    lines = ["### أبرز الموظفين حسب مؤشر الأداء"]
    for index, row in enumerate(rows, start=1):
        lines.append(
            f"{index}. **{row.get('name')}** — {row.get('role')}، {row.get('department')} — "
            f"مؤشر الأداء {_fmt(row.get('performance_score'))} من 5"
        )
    return "\n".join(lines)


def _compose_db(data: dict[str, Any]) -> str:
    rows = data.get("rows") or []
    columns = [str(c) for c in (data.get("columns") or [])]
    if not rows:
        return "### نتيجة قاعدة البيانات\nلم يُرجع الاستعلام أي صفوف مطابقة."
    colset = set(columns)
    if "month" in colset and "revenue" in colset:
        section = _compose_sales_months(rows)
    elif "product" in colset and "revenue" in colset:
        section = _compose_grouped_sales(rows, "product", "المبيعات حسب المنتج")
    elif "region" in colset and "revenue" in colset:
        section = _compose_grouped_sales(rows, "region", "المبيعات حسب المنطقة")
    elif "segment" in colset and "customers_count" in colset:
        section = _compose_customers_segments(rows)
    elif "lifetime_value" in colset and "name" in colset:
        section = _compose_top_customers(rows)
    elif "department" in colset and "employees_count" in colset:
        section = _compose_employees_departments(rows)
    elif "performance_score" in colset and "name" in colset:
        section = _compose_top_employees(rows)
    else:
        headers = [_COLUMN_LABELS.get(col, col) for col in columns]
        table_rows = [[row.get(col) for col in columns] for row in rows[:12]]
        section = "### نتيجة قاعدة البيانات\n" + _markdown_table(headers, table_rows)
    truncated_note = "\n\n> النتيجة اقتصرت على الحد الأقصى المسموح به من الصفوف." if data.get("truncated") else ""
    return section + truncated_note + "\n\n> المصدر: قاعدة البيانات الداخلية — استعلام قراءة فقط عبر أداة البحث في قاعدة البيانات."


def _parse_sections(content: str) -> list[dict[str, str]]:
    sections: list[dict[str, str]] = []
    current: dict[str, Any] | None = None
    for line in content.splitlines():
        heading = re.match(r"^(#{2,4})\s+(.*)$", line.strip())
        if heading:
            if current:
                sections.append({"heading": current["heading"], "body": "\n".join(current["body"]).strip()})
            current = {"heading": heading.group(2).strip(), "body": []}
        elif current is not None:
            current["body"].append(line)
    if current:
        sections.append({"heading": current["heading"], "body": "\n".join(current["body"]).strip()})
    return [s for s in sections if s["heading"]]


def _file_excerpt(query: str, content: str) -> tuple[str, list[str]]:
    sections = _parse_sections(content)
    if not sections:
        return content[:1800].strip(), []
    query_tokens = _query_tokens(query)
    scored: list[tuple[int, int, dict[str, str]]] = []
    for index, section in enumerate(sections):
        heading_tokens = _query_tokens(section["heading"])
        body_tokens = _query_tokens(section["body"])
        score = 4 * len(query_tokens & heading_tokens) + len(query_tokens & body_tokens)
        scored.append((score, index, section))
    ranked = sorted(scored, key=lambda item: (-item[0], item[1]))
    selected = [item for item in ranked if item[0] > 0][:2]
    if not selected:
        selected = [(0, i, sections[i]) for i in range(min(2, len(sections)))]
    selected.sort(key=lambda item: item[1])
    parts: list[str] = []
    used_headings: list[str] = []
    total_chars = 0
    for _, _, section in selected:
        block = f"#### {section['heading']}\n{section['body']}".strip()
        if total_chars + len(block) > 1900:
            remaining = max(0, 1900 - total_chars)
            if remaining > 80:
                parts.append(block[:remaining].rstrip() + " …")
                used_headings.append(section["heading"])
            break
        parts.append(block)
        used_headings.append(section["heading"])
        total_chars += len(block)
    return "\n\n".join(parts), used_headings


def _compose_file(query: str, data: dict[str, Any]) -> str:
    title = data.get("title") or data.get("file") or "ملف المعرفة"
    file_name = data.get("file", "")
    excerpt, _ = _file_excerpt(query, data.get("content", ""))
    truncated_note = (
        "\n\n> ملاحظة: الملف أطول من الحد المقروء في هذه الأداة، لذا يعرض الملخص المقاطع الأكثر صلة فقط."
        if data.get("truncated")
        else ""
    )
    return (
        f"### ملخص من «{title}»\n{excerpt}{truncated_note}\n\n"
        f"> المصدر: `{file_name}` — أداة قارئ الملفات (قراءة فقط من مجلد المعرفة المصرّح به)."
    )


def _compose_file_create(data: dict[str, Any]) -> str:
    path = data.get("file", "")
    chars = data.get("char_count", 0)
    sensitive_note = (
        "\n\n> تنبيه: اسم الملف يشير إلى ملف معرفة حساس محتمل، فراجعه قبل الاعتماد عليه."
        if data.get("sensitive")
        else ""
    )
    return (
        "### تم إنشاء الملف\n"
        f"- **المسار:** `{path}`\n"
        f"- **عدد الأحرف:** {_fmt(chars)}\n\n"
        "> أُنشئ الملف داخل مجلد المعرفة بعد موافقة المستخدم، دون استبدال أي ملف موجود."
        f"{sensitive_note}"
    )


def _compose_file_edit(data: dict[str, Any]) -> str:
    path = data.get("file", "")
    replacements = data.get("replacements", 1)
    chars = data.get("char_count", 0)
    sensitive_note = (
        "\n\n> تنبيه: اسم الملف يشير إلى ملف معرفة حساس محتمل؛ حُفظت نسخة احتياطية من نسخته السابقة."
        if data.get("sensitive")
        else ""
    )
    return (
        "### تم تعديل الملف\n"
        f"- **المسار:** `{path}`\n"
        f"- **عدد الاستبدالات:** {_fmt(replacements)}\n"
        f"- **عدد الأحرف بعد التعديل:** {_fmt(chars)}\n\n"
        "> طُبّق التعديل بعد موافقة المستخدم، مع حفظ نسخة احتياطية من المحتوى السابق."
        f"{sensitive_note}"
    )


def _compose_document_search(data: dict[str, Any]) -> str:
    results = [item for item in (data.get("results") or []) if isinstance(item, dict)]
    if not results:
        notice = data.get("notice") or "لم يُعثر على مقاطع مطابقة في المستندات المرفوعة."
        return (
            "### البحث في المستندات\n"
            f"{notice}\n\n"
            "> لم يُستشهد بأي مصدر لأن البحث لم يُرجع مقاطع مطابقة."
        )
    lines = [
        "### نتائج البحث في المستندات",
        f"- **عدد المقاطع المسترجعة:** {len(results)}",
        "",
    ]
    sources: list[str] = []
    for item in results:
        citation = item.get("citation") or "[?]"
        document = item.get("document") or "مستند"
        title = item.get("title") or document
        location = item.get("location") or ""
        heading = f"#### {citation} {title}" + (f" — {location}" if location else "")
        content = str(item.get("content") or "").strip()
        if len(content) > 700:
            content = content[:700].rstrip() + " …"
        lines.append(heading)
        lines.append(content)
        if location:
            lines.append(f"*المصدر: `{document}` — {location}*")
        else:
            lines.append(f"*المصدر: `{document}`*")
        lines.append("")
        sources.append(f"- {citation} `{document}`" + (f" — {location}" if location else ""))
    return (
        "\n".join(lines).rstrip()
        + "\n\n### المصادر\n"
        + "\n".join(sources)
    )


def _compose_screen_capture(data: dict[str, Any]) -> str:
    width = _fmt(data.get("width") or 0)
    height = _fmt(data.get("height") or 0)
    monitor = data.get("monitor") or "الشاشة الرئيسية"
    file_name = data.get("file") or data.get("filename") or "screenshot.png"
    size_bytes = int(data.get("size_bytes") or 0)
    size_label = f"{size_bytes / 1024:.1f} كيلوبايت" if size_bytes else "غير محدد"
    return (
        "### تم التقاط لقطة الشاشة\n"
        f"- **الملف:** `{file_name}`\n"
        f"- **الشاشة:** {monitor}\n"
        f"- **الأبعاد:** {width}×{height} بكسل\n"
        f"- **الحجم:** {size_label}\n\n"
        "> حُفظت اللقطة في ملف PNG مستقل وأُرفقت بصرياً للنموذج. "
        "الوضع التجريبي المحلي لا يحلل محتوى الصور بصرياً؛ استخدم مزوداً يدعم الرؤية "
        "(مثل OpenAI أو Claude أو OpenRouter) لتحليل ما تظهره الشاشة."
    )


def _compose_final(query: str, tool_messages: list[dict[str, Any]]) -> str:
    sections: list[str] = []
    for message in tool_messages:
        name = message.get("name", "")
        try:
            envelope = json.loads(message.get("content", "{}"))
        except (json.JSONDecodeError, TypeError):
            envelope = {"ok": False, "error": "تعذّرت قراءة نتيجة الأداة."}
        if not envelope.get("ok"):
            error = envelope.get("error") or "خطأ غير معروف"
            sections.append(f"### تعذّر تنفيذ أداة «{TOOL_TITLES.get(name, name)}»\n{error}")
            continue
        data = envelope.get("data") or {}
        if name == "calculator":
            sections.append(_compose_calculator(data))
        elif name == "database_lookup":
            sections.append(_compose_db(data))
        elif name == "file_reader":
            sections.append(_compose_file(query, data))
        elif name == "file_create":
            sections.append(_compose_file_create(data))
        elif name == "file_edit":
            sections.append(_compose_file_edit(data))
        elif name == "document_search":
            sections.append(_compose_document_search(data))
        elif name == "screen_capture":
            sections.append(_compose_screen_capture(data))
    if not sections:
        return "لم تُنفَّذ أي أداة، لذا لا توجد نتائج لصياغة إجابة منها."
    body = "\n\n---\n\n".join(sections)
    return body + "\n\n---\n\n*أُعدّت هذه الإجابة في الوضع التجريبي المحلي استناداً إلى مخرجات الأدوات أعلاه.*"


def _split_attachment_message(content: str) -> tuple[str, list[dict[str, Any]]]:
    """يفصل نص المهمة عن كتلة المرفقات التي يضيفها خادم المنصة إلى رسالة المستخدم."""
    block_match = re.search(r"<attachments>\s*(.*?)\s*</attachments>", content, re.DOTALL)
    if not block_match:
        return content, []
    attachments: list[dict[str, Any]] = []
    for item in re.finditer(
        r"<attachment\b([^>]*)>(.*?)</attachment>", block_match.group(1), re.DOTALL
    ):
        attrs: dict[str, str] = {}
        for attr in re.finditer(r"""(\w+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", item.group(1)):
            raw_value = attr.group(2) if attr.group(2) is not None else attr.group(3)
            attrs[attr.group(1)] = html.unescape(raw_value or "")
        attachments.append(
            {
                "name": attrs.get("name") or "ملف",
                "type": attrs.get("type") or "text",
                "mime": attrs.get("mime") or "",
                "width": attrs.get("width") or "",
                "height": attrs.get("height") or "",
                "truncated": attrs.get("truncated") == "true",
                "content": item.group(2).strip(),
            }
        )
    marker = "المهمة المطلوبة من المستخدم:"
    after = content[block_match.end():].strip()
    before = content[:block_match.start()].strip()
    if marker in after:
        task = after.split(marker, 1)[1].strip()
    elif after:
        task = after
    elif marker in before:
        task = before.split(marker, 1)[1].strip()
    else:
        task = before
    return task, attachments


def _attachment_excerpt(question: str, content: str, limit: int = 1200) -> str:
    content = content.strip()
    if len(content) <= limit:
        return content
    tokens = _query_tokens(question)
    if tokens:
        paragraphs = [part.strip() for part in re.split(r"\n+", content) if part.strip()]
        scored: list[tuple[int, int, str]] = []
        for index, paragraph in enumerate(paragraphs):
            overlap = len(tokens & _query_tokens(paragraph))
            if overlap:
                scored.append((overlap, index, paragraph))
        if scored:
            scored.sort(key=lambda item: (-item[0], item[1]))
            chosen = sorted(scored[:2], key=lambda item: item[1])
            parts: list[str] = []
            used = 0
            for _, _, paragraph in chosen:
                remaining = limit - used
                if remaining < 80:
                    break
                chunk = (
                    paragraph
                    if len(paragraph) <= remaining
                    else paragraph[:remaining].rstrip() + " …"
                )
                parts.append(chunk)
                used += len(chunk) + 2
            if parts:
                return "\n\n".join(parts)
    return content[:limit].rstrip() + " …"


def _compose_attachments(question: str, attachments: list[dict[str, Any]]) -> str:
    lines = ["### تحليل المرفقات"]
    lines.append(f"- **عدد الملفات المرفقة:** {len(attachments)}")
    image_count = 0
    for attachment in attachments:
        type_label = attachment.get("type") or "ملف"
        if type_label == "image":
            image_count += 1
            mime = attachment.get("mime") or "صورة"
            width = attachment.get("width") or ""
            height = attachment.get("height") or ""
            dims = f"، {width}×{height} بكسل" if width and height else ""
            lines.append(f"- **{attachment['name']}** (صورة {mime}{dims})")
        else:
            char_count = len(attachment.get("content") or "")
            lines.append(f"- **{attachment['name']}** ({type_label}، {_fmt(char_count)} حرفاً)")
    for attachment in attachments:
        if attachment.get("type") == "image":
            mime = attachment.get("mime") or "صورة"
            width = attachment.get("width") or ""
            height = attachment.get("height") or ""
            dims = f"، {width}×{height} بكسل" if width and height else ""
            lines.append(f"\n#### صورة «{attachment['name']}»")
            lines.append(
                f"استُلمت الصورة المرفقة ({mime}{dims}) وأُرسلت بصرياً إلى النموذج المختار. "
                "الوضع التجريبي المحلي لا يحلّل محتوى الصور بصرياً، لذا لا يستطيع وصف الصورة أو قراءة النص بداخلها."
            )
            lines.append(
                "> لتحليل الصورة فعلياً اختر مزوّداً ونموذجاً يدعم الرؤية (Vision) ثم أعد إرسال الرسالة نفسها."
            )
            continue
        content = str(attachment.get("content") or "").strip()
        lines.append(f"\n#### من الملف «{attachment['name']}»")
        if content:
            lines.append(_attachment_excerpt(question, content))
        else:
            lines.append("لم يتّسع سياق المهمة لعرض محتوى هذا المرفق.")
        if attachment.get("truncated"):
            lines.append("\n> ملاحظة: الملف أطول من الحد المستخرج، لذا يعرض المقتطف جزءاً من محتواه.")
    if image_count == len(attachments):
        footer = "أُعدّت هذه الإجابة في الوضع التجريبي المحلي استناداً إلى بيانات الصورة الوصفية فقط."
    else:
        footer = "أُعدّت هذه الإجابة في الوضع التجريبي المحلي استناداً إلى النص المستخرج من المرفقات."
    lines.append(f"\n---\n*{footer}*")
    return "\n".join(lines)


def _estimate_tokens(text: str) -> int:
    return max(1, int(round(len(text) / 3.2)))


class DemoAdapter:
    """محوّل متوافق مع واجهة المحوّلات الحقيقية، يعمل محلياً وبنتائج حتمية."""

    provider_id = "demo"
    model = "demo-agent"

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        available = [tool.get("function", {}).get("name", "") for tool in tools]
        last = messages[-1] if messages else {}
        if last.get("role") == "tool":
            trailing: list[dict[str, Any]] = []
            for message in reversed(messages):
                if message.get("role") != "tool":
                    break
                trailing.append(message)
            trailing.reverse()
            user_query = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
            content = _compose_final(user_query, trailing)
            return LLMResponse(
                content=content,
                input_tokens=_estimate_tokens(json.dumps(messages, ensure_ascii=False)),
                output_tokens=_estimate_tokens(content),
                cost_usd=0.0,
                model_used="demo-agent",
            )

        if last.get("role") == "user" and last.get("images") and "<attachments>" not in str(last.get("content", "")):
            # رسالة صور يضيفها المحرّك بعد أداة screen_capture (أو أي أداة تُرجع صوراً).
            trailing_tools: list[dict[str, Any]] = []
            for message in reversed(messages[:-1]):
                if message.get("role") != "tool":
                    break
                trailing_tools.append(message)
            trailing_tools.reverse()
            if trailing_tools:
                content = _compose_final("", trailing_tools)
            else:
                filenames = "، ".join(
                    str((image or {}).get("filename") or "صورة") for image in last.get("images") or []
                )
                content = (
                    "### تم التقاط الصور\n"
                    f"- **الصور:** {filenames}\n\n"
                    "> الوضع التجريبي المحلي لا يحلل محتوى الصور بصرياً؛ استخدم مزوداً يدعم الرؤية."
                )
            return LLMResponse(
                content=content,
                input_tokens=_estimate_tokens(json.dumps(messages, ensure_ascii=False)),
                output_tokens=_estimate_tokens(content),
                cost_usd=0.0,
                model_used="demo-agent",
            )

        user_query, attachments = _split_attachment_message(last.get("content", ""))
        if attachments:
            content = _compose_attachments(user_query, attachments)
            return LLMResponse(
                content=content,
                input_tokens=_estimate_tokens(json.dumps(messages, ensure_ascii=False)),
                output_tokens=_estimate_tokens(content),
                cost_usd=0.0,
                model_used="demo-agent",
            )
        specs = _plan(user_query)
        # إذا كان الوكيل يملك البحث في المستندات فقط وجاء السؤال بصياغة طبيعية
        # (مثل «ما مدة الإجازة المرضية؟») نوجّه المهمة إليه بدلاً من قارئ ملفات المعرفة.
        if "document_search" in available:
            planned = {spec["name"] for spec in specs}
            folded = _fold(user_query).strip(" ؟?!.،")
            generic = folded in {
                "مرحبا", "اهلا", "اهلا بك", "السلام عليكم", "هلا", "صباح الخير", "مساء الخير",
            } or any(
                word in folded
                for word in ("ما الذي تستطيع", "ماذا تستطيع", "قدراتك", "ماذا يمكنك", "مساعدة", "كيف تعمل")
            )
            if not generic and planned <= {"file_reader"} and not (planned & set(available)):
                specs = [
                    {
                        "name": "document_search",
                        "arguments": {"query": user_query.strip()[:1000], "top_k": 4},
                    }
                ]
        allowed = [spec for spec in specs if spec["name"] in available]
        missing = list(dict.fromkeys(spec["name"] for spec in specs if spec["name"] not in available))

        if allowed:
            calls = [
                ToolCall(
                    id=_call_id(spec["name"], spec["arguments"], index),
                    name=spec["name"],
                    arguments=spec["arguments"],
                )
                for index, spec in enumerate(allowed)
            ]
            call_text = json.dumps([{"name": c.name, "arguments": c.arguments} for c in calls], ensure_ascii=False)
            return LLMResponse(
                content="",
                tool_calls=calls,
                input_tokens=_estimate_tokens(json.dumps(messages, ensure_ascii=False)),
                output_tokens=_estimate_tokens(call_text),
                cost_usd=0.0,
                model_used="demo-agent",
            )

        content = _direct_answer(user_query, available, missing)
        return LLMResponse(
            content=content,
            input_tokens=_estimate_tokens(json.dumps(messages, ensure_ascii=False)),
            output_tokens=_estimate_tokens(content),
            cost_usd=0.0,
            model_used="demo-agent",
        )
