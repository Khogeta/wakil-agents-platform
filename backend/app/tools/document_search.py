"""أداة البحث الدلالي في المستندات المرفوعة: قراءة فقط مع مراجع للمصادر."""
from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, Field

from ..documents import DocumentError, search_documents
from .base import BaseTool, ToolInputError


class DocumentSearchArgs(BaseModel):
    query: str = Field(
        ...,
        min_length=2,
        max_length=1000,
        description="سؤال البحث أو عبارته بصيغة طبيعية، مثل: شروط الإجازة المرضية.",
    )
    top_k: int = Field(
        default=4,
        ge=1,
        le=8,
        description="أقصى عدد مقاطع مسترجعة من المستندات (1 إلى 8).",
    )


class DocumentSearchTool(BaseTool):
    name: ClassVar[str] = "document_search"
    title_ar: ClassVar[str] = "البحث في المستندات"
    description_ar: ClassVar[str] = (
        "تبحث دلالياً في المستندات المرفوعة (PDF و CSV) داخل المنصة وتعيد أكثر المقاطع صلة "
        "بالسؤال مع مرجع لكل مقطع (اسم الملف والموضع) لتوثيق الإجابة. "
        "استخدم هذه الأداة عند الحاجة إلى معلومات من المستندات المرفوعة، "
        "واذكر المراجع بين قوسين مربعين مثل [1] في الإجابة النهائية."
    )
    category_ar: ClassVar[str] = "معرفة"
    permission_ar: ClassVar[str] = "بحث دلالي قراءة فقط في المستندات المرفوعة"
    risk_ar: ClassVar[str] = "منخفض"
    example_ar: ClassVar[str] = "ابحث في المستندات المرفوعة عن شروط الإجازة المرضية."
    args_model: ClassVar[type[BaseModel]] = DocumentSearchArgs

    async def run(self, args: DocumentSearchArgs) -> dict[str, Any]:
        try:
            result = search_documents(args.query, args.top_k)
        except DocumentError as exc:
            raise ToolInputError(exc.message) from exc
        data = result.model_dump()
        data["note_ar"] = (
            "نتائج بحث دلالي محلي في المستندات المرفوعة؛ استخدم المراجع [1] و[2] "
            "عند الاستشهاد بالمعلومات ولا تختلق مصادر."
        )
        return data
