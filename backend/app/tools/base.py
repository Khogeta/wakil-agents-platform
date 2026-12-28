"""الأساس المشترك للأدوات: مخططات صريحة، تحقق من المدخلات، وأخطاء عربية."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError


class ToolInputError(Exception):
    """خطأ قابل للعرض ناتج عن مدخلات غير صالحة أو رفض أمني."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class BaseTool(ABC):
    name: ClassVar[str]
    title_ar: ClassVar[str]
    description_ar: ClassVar[str]
    category_ar: ClassVar[str]
    permission_ar: ClassVar[str]
    risk_ar: ClassVar[str]
    example_ar: ClassVar[str]
    args_model: ClassVar[type[BaseModel]]
    # الأدوات الأصلية الحسّاسة (مثل كتابة الملفات) تتطلب موافقة بشرية قبل كل استدعاء.
    requires_approval: ClassVar[bool] = False
    approval_group_ar: ClassVar[str] = "أدوات المنصة"

    def approval_reason(self, arguments: dict[str, Any]) -> str:
        """شرح عربي يظهر للمستخدم في بطاقة الموافقة قبل تنفيذ الأداة."""
        return (
            f"الأداة «{self.title_ar}» تنفّذ عملية محلية قد تغيّر البيانات "
            "وتتطلب موافقتك قبل التنفيذ."
        )

    def parameters(self) -> dict[str, Any]:
        return self.args_model.model_json_schema()

    def openai_schema(self) -> dict[str, Any]:
        """تمثيل الأداة بصيغة استدعاء الأدوات القياسية."""
        schema = self.parameters()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description_ar,
                "parameters": schema,
            },
        }

    async def execute(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise ToolInputError(f"مدخلات الأداة «{self.title_ar}» يجب أن تكون كائن JSON.")
        try:
            args = self.args_model.model_validate(arguments)
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(part) for part in first.get("loc", [])) or "المدخلات"
            reason = first.get("msg", "قيمة غير صالحة")
            raise ToolInputError(
                f"مدخلات الأداة «{self.title_ar}» غير صالحة في الحقل «{field}»: {reason}"
            ) from exc
        return await self.run(args)

    @abstractmethod
    async def run(self, args: Any) -> dict[str, Any]:
        raise NotImplementedError
