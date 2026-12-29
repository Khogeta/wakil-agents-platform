"""أداة قراءة الملفات: وصول مقيد إلى مجلد المعرفة المصرّح به فقط."""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from ..storage_settings import get_workspace_paths
from .base import BaseTool, ToolInputError

ALLOWED_EXTENSIONS = {".md", ".txt", ".csv"}


class FileReaderArgs(BaseModel):
    path: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description=(
            "المسار النسبي لملف داخل مجلد المعرفة المصرّح به. "
            "الملفات المتاحة: hr_policy.md (سياسة الموارد البشرية والإجازات)، "
            "pricing_guide.md (دليل التسعير والباقات)، "
            "sales_report_2025.md (تقرير المبيعات السنوي)، "
            "company_overview.md (نظرة عامة على الشركة)."
        ),
    )
    max_chars: int = Field(default=3500, ge=300, le=8000, description="الحد الأقصى لعدد الأحرف المقروءة.")


class FileReaderTool(BaseTool):
    name: ClassVar[str] = "file_reader"
    title_ar: ClassVar[str] = "قارئ الملفات"
    description_ar: ClassVar[str] = (
        "تقرأ ملفات المعرفة المصرّح بها داخل المنصة (سياسات، أدلة، تقارير) وتعيد محتواها مع مصدرها. "
        "الوصول مقصور على مجلد المعرفة المخصص، ولا يمكنها الخروج منه أو تعديل الملفات."
    )
    category_ar: ClassVar[str] = "معرفة"
    permission_ar: ClassVar[str] = "قراءة ملفات مصرّح بها فقط"
    risk_ar: ClassVar[str] = "منخفض"
    example_ar: ClassVar[str] = "لخّص سياسة الإجازات السنوية من ملف الموارد البشرية."
    args_model: ClassVar[type[BaseModel]] = FileReaderArgs

    async def run(self, args: FileReaderArgs) -> dict[str, Any]:
        base = get_workspace_paths().files_dir
        base.mkdir(parents=True, exist_ok=True)
        raw = args.path.strip().replace("\\", "/")
        if raw.startswith("/") or ":" in raw or ".." in Path(raw).parts:
            raise ToolInputError("المسار غير مسموح به. استخدم اسماً نسبياً لملف داخل مجلد المعرفة.")
        target = (base / raw).resolve()
        if not target.is_relative_to(base):
            raise ToolInputError("لا يُسمح بالوصول خارج مجلد المعرفة المصرّح به.")
        if target.suffix.lower() not in ALLOWED_EXTENSIONS:
            raise ToolInputError("نوع الملف غير مدعوم. الأنواع المسموحة: Markdown وTXT وCSV.")
        if not target.is_file():
            available = ", ".join(sorted(p.name for p in base.iterdir() if p.is_file())) or "لا توجد ملفات"
            raise ToolInputError(f"الملف «{raw}» غير موجود. الملفات المتاحة: {available}.")
        content = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(content) > args.max_chars
        excerpt = content[: args.max_chars]
        title = target.stem
        for line in content.splitlines():
            if line.strip().startswith("#"):
                title = line.strip().lstrip("#").strip()
                break
        return {
            "file": raw,
            "title": title,
            "content": excerpt,
            "char_count": len(content),
            "returned_chars": len(excerpt),
            "truncated": truncated,
            "source_ar": f"ملف المعرفة: {raw}",
            "note_ar": "قراءة فقط من مجلد المعرفة المصرّح به.",
        }
