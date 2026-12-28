"""أداة إنشاء ملف جديد داخل مجلد المعرفة المصرّح به، بموافقة بشرية أولاً."""
from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator

from .base import BaseTool, ToolInputError
from .file_utils import (
    MAX_FILE_CHARS,
    looks_sensitive,
    resolve_inside_files_dir,
)


class FileCreateArgs(BaseModel):
    path: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description=(
            "المسار النسبي للملف الجديد داخل مجلد المعرفة، مثل: reports/monthly_summary.md "
            "أو notes.txt. يمكن استخدام أي امتداد نصي، ولا يُسمح بالمسارات المطلقة أو «..»."
        ),
    )
    content: str = Field(
        ...,
        max_length=MAX_FILE_CHARS,
        description="المحتوى النصي الكامل للملف الجديد بترميز UTF-8.",
    )

    @field_validator("content")
    @classmethod
    def _text_only(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("المحتوى يحتوي على محرف غير نصي (NUL) وغير مسموح به")
        return value


class FileCreateTool(BaseTool):
    name: ClassVar[str] = "file_create"
    title_ar: ClassVar[str] = "إنشاء ملف"
    description_ar: ClassVar[str] = (
        "تنشئ ملفاً نصياً جديداً داخل مجلد ملفات المعرفة المصرّح به وتكتب فيه المحتوى المطلوب "
        "(Markdown أو TXT أو JSON أو CSV أو أي امتداد نصي آخر). لا تستبدل الملفات الموجودة، "
        "وتتوقف قبل كل إنشاء لطلب موافقة المستخدم. استخدم أداة تعديل الملف لتغيير ملف موجود."
    )
    category_ar: ClassVar[str] = "معرفة"
    permission_ar: ClassVar[str] = "إنشاء ملفات جديدة داخل مجلد المعرفة بموافقة بشرية"
    risk_ar: ClassVar[str] = "متوسط — كتابة ملفات محلية بموافقة بشرية"
    example_ar: ClassVar[str] = "أنشئ ملف notes.md يحتوي ملخصاً موجزاً لخطة العمل."
    args_model: ClassVar[type[BaseModel]] = FileCreateArgs
    requires_approval: ClassVar[bool] = True
    approval_group_ar: ClassVar[str] = "ملفات المعرفة"

    def approval_reason(self, arguments: dict[str, Any]) -> str:
        raw_path = str(arguments.get("path") or "الملف المحدد").strip().replace("\\", "/") or "الملف المحدد"
        content = arguments.get("content")
        size = len(content) if isinstance(content, str) else 0
        sensitive = " تنبيه: اسم الملف يشير إلى ملف معرفة حساس محتمل." if looks_sensitive(raw_path) else ""
        return (
            f"ستنشئ الأداة ملفاً جديداً بالمسار «{raw_path}» داخل مجلد ملفات المعرفة "
            f"بمحتوى من {size} حرفاً.{sensitive} لن يُكتب أي ملف قبل موافقتك، "
            "ولن تُستبدل الملفات الموجودة."
        )

    async def run(self, args: FileCreateArgs) -> dict[str, Any]:
        base, target, relative = resolve_inside_files_dir(args.path)
        if target.exists() or target.is_symlink():
            raise ToolInputError(
                f"الملف «{relative}» موجود مسبقاً. لا تسمح أداة الإنشاء باستبدال الملفات؛ "
                "استخدم أداة تعديل الملف بدلاً من ذلك."
            )
        content = args.content.replace("\r\n", "\n").replace("\r", "\n")
        data = content.encode("utf-8")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ToolInputError(f"تعذّر إنشاء المجلد المطلوب للملف «{relative}».") from exc
        if not target.parent.resolve().is_relative_to(base):
            raise ToolInputError("لا يُسمح بالكتابة خارج مجلد المعرفة المصرّح به.")
        created = False
        try:
            handle = target.open("xb")
            created = True
            with handle:
                handle.write(data)
        except FileExistsError as exc:
            raise ToolInputError(
                f"الملف «{relative}» موجود مسبقاً. لا تسمح أداة الإنشاء باستبدال الملفات؛ "
                "استخدم أداة تعديل الملف بدلاً من ذلك."
            ) from exc
        except OSError as exc:
            if created:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ToolInputError(
                f"تعذّر إنشاء الملف «{relative}». تحقق من الصلاحيات والمساحة المتاحة."
            ) from exc
        return {
            "file": relative,
            "action": "created",
            "char_count": len(content),
            "bytes_written": len(data),
            "sensitive": looks_sensitive(relative),
            "source_ar": f"ملف المعرفة: {relative}",
            "note_ar": "أُنشئ الملف الجديد داخل مجلد المعرفة بعد موافقة المستخدم.",
        }
