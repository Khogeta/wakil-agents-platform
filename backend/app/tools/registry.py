"""سجل الأدوات: نقطة الاكتشاف الوحيدة التي يستخدمها المحرّك والواجهة البرمجية."""
from __future__ import annotations

from typing import Any

from .base import BaseTool, ToolInputError
from .calculator import CalculatorTool
from .database_lookup import DatabaseLookupTool
from .document_search import DocumentSearchTool
from .file_create import FileCreateTool
from .file_edit import FileEditTool
from .file_reader import FileReaderTool
from .screen_capture import ScreenCaptureTool
from .web_browse import WebBrowseTool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}
        for tool in (
            CalculatorTool(),
            DatabaseLookupTool(),
            FileReaderTool(),
            FileCreateTool(),
            FileEditTool(),
            DocumentSearchTool(),
            ScreenCaptureTool(),
            WebBrowseTool(),
        ):
            self.register(tool)

    def register(self, tool: BaseTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"الأداة «{tool.name}» مسجّلة مسبقاً.")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def has(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> BaseTool:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(name)
        return tool

    def resolve(self, names: list[str]) -> list[BaseTool]:
        """يعيد فقط الأدوات الموجودة فعلاً في السجل؛ يتجاهل أي اسم غير معروف بأمان."""
        return [self._tools[name] for name in names if name in self._tools]

    def openai_schemas(self, names: list[str]) -> list[dict[str, Any]]:
        return [tool.openai_schema() for tool in self.resolve(names)]

    def catalog(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "title_ar": tool.title_ar,
                "description_ar": tool.description_ar,
                "category_ar": tool.category_ar,
                "permission_ar": tool.permission_ar,
                "risk_ar": tool.risk_ar,
                "example_ar": tool.example_ar,
                "parameters": tool.parameters(),
                "enabled": True,
                "requires_approval": tool.requires_approval,
            }
            for tool in self._tools.values()
        ]


_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry


__all__ = ["BaseTool", "ToolInputError", "ToolRegistry", "get_registry"]
