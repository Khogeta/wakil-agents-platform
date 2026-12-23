"""أداة الآلة الحاسبة: تقييم آمن للعبارات الحسابية دون تنفيذ أي كود."""
from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from .base import BaseTool, ToolInputError


class CalculatorArgs(BaseModel):
    expression: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="عبارة حسابية بالأرقام والعمليات، مثل: (1250 * 0.15) + 200",
    )


_ARABIC_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫×÷−—^٪",
    "01234567890123456789.*/-**%",
)
_REPLACEMENTS = str.maketrans({"×": "*", "÷": "/", "−": "-", "—": "-", "^": "**", "٪": "%"})
_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_ALLOWED_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round, "min": min, "max": max}
MAX_ABS_RESULT = 1e15


def _strip_thousands_separators(text: str) -> str:
    """يحذف الفواصل الألفية (2,400) دون المساس بفواصل وسائط الدوال مثل max(1, 5)."""
    out: list[str] = []
    call_stack: list[bool] = []
    previous = ""
    for index, char in enumerate(text):
        if char == "(":
            call_stack.append(previous.isalpha() or previous == "_")
            out.append(char)
        elif char == ")":
            if call_stack:
                call_stack.pop()
            out.append(char)
        elif char == ",":
            follows_thousands_group = bool(re.match(r"\d{3}(?:\D|$)", text[index + 1 :]))
            # خارج استدعاء الدوال تكون الفاصلة فاصلة ألفية (2,400)، وداخلها فاصلة وسائط max(1, 5)
            if not any(call_stack) and follows_thousands_group:
                continue
            out.append(char)
        else:
            out.append(char)
        if not char.isspace():
            previous = char
    return "".join(out)


def _normalize_expression(raw: str) -> str:
    text = raw.translate(_ARABIC_DIGITS).translate(_REPLACEMENTS).strip()
    # الفاصلة الألفية ليست عملية حسابية: 2,400 تعني 2400
    text = _strip_thousands_separators(text.replace("٬", ""))
    # النسبة المئوية: 15% تعني 0.15
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", text)
    return text


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ToolInputError("العبارة تحتوي على قيمة غير رقمية.")
        return float(node.value)
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_BINOPS:
            raise ToolInputError("العبارة تحتوي على عملية حسابية غير مدعومة.")
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if op_type is ast.Pow:
            if abs(right) > 100 or (abs(left) > 1 and right > 20):
                raise ToolInputError("الأس كبير جداً؛ استخدم قيماً أصغر.")
        if op_type is ast.Div and right == 0:
            raise ToolInputError("لا يمكن القسمة على صفر.")
        result = _ALLOWED_BINOPS[op_type](left, right)
        if not math.isfinite(result) or abs(result) > MAX_ABS_RESULT:
            raise ToolInputError("الناتج خارج النطاق المسموح به.")
        return float(result)
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_UNARY:
            raise ToolInputError("العبارة تحتوي على عملية أحادية غير مدعومة.")
        return _ALLOWED_UNARY[op_type](_evaluate(node.operand))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
            raise ToolInputError("الدالة المستخدمة غير مسموحة. المتاح: الجذر التربيعي، القيمة المطلقة، التقريب، الأدنى، الأعلى.")
        if node.keywords:
            raise ToolInputError("لا تُقبل الوسائط المسماة في الدوال الحسابية.")
        values = [_evaluate(arg) for arg in node.args]
        if not values:
            raise ToolInputError("الدالة الحسابية تحتاج إلى قيمة واحدة على الأقل.")
        try:
            result = _ALLOWED_FUNCS[node.func.id](*values)
        except (ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
            raise ToolInputError("تعذّر حساب الدالة بهذه القيم.") from exc
        if not math.isfinite(result) or abs(result) > MAX_ABS_RESULT:
            raise ToolInputError("الناتج خارج النطاق المسموح به.")
        return float(result)
    raise ToolInputError("العبارة تحتوي على عنصر غير مسموح به. استخدم الأرقام والعمليات الحسابية فقط.")


def _clean_number(value: float) -> int | float:
    if abs(value - round(value)) < 1e-9:
        return int(round(value))
    return round(value, 6)


class CalculatorTool(BaseTool):
    name: ClassVar[str] = "calculator"
    title_ar: ClassVar[str] = "الآلة الحاسبة"
    description_ar: ClassVar[str] = (
        "تحسب عبارات رياضية بدقة وبشكل آمن دون تنفيذ كود. "
        "تدعم الجمع والطرح والضرب والقسمة والأس والنسبة المئوية والدوال "
        "(الجذر التربيعي sqrt، القيمة المطلقة abs، التقريب round، الأدنى min، الأعلى max). "
        "مثال: (1250 * 0.15) + 200 أو 15% من 2400 تُكتب 2400 * 15%."
    )
    category_ar: ClassVar[str] = "حساب"
    permission_ar: ClassVar[str] = "قراءة وحساب فقط"
    risk_ar: ClassVar[str] = "منخفض"
    example_ar: ClassVar[str] = "ما قيمة خصم 15% على مبلغ 2400 ريال؟"
    args_model: ClassVar[type[BaseModel]] = CalculatorArgs

    async def run(self, args: CalculatorArgs) -> dict[str, Any]:
        expression = _normalize_expression(args.expression)
        if not expression:
            raise ToolInputError("العبارة الحسابية فارغة.")
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ToolInputError("تعذّر فهم العبارة الحسابية. تأكد من كتابة الأرقام والعمليات بشكل صحيح.") from exc
        result = _clean_number(_evaluate(tree))
        return {
            "expression": args.expression.strip(),
            "normalized_expression": expression,
            "result": result,
            "note_ar": "تم الحساب محلياً داخل المنصة باستخدام تقييم آمن للعبارة.",
        }
