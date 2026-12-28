"""أداة تعديل ملف موجود داخل مجلد المعرفة، باستبدال حرفي آمن وبموافقة بشرية."""
from __future__ import annotations

import codecs
from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator

from .base import BaseTool, ToolInputError
from .file_utils import (
    MAX_EDIT_RESULT_CHARS,
    MAX_FILE_CHARS,
    atomic_write_bytes,
    looks_sensitive,
    resolve_inside_files_dir,
    write_backup,
)


class FileEditArgs(BaseModel):
    path: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="المسار النسبي لملف موجود داخل مجلد المعرفة، مثل: company_overview.md.",
    )
    old_text: str = Field(
        ...,
        min_length=1,
        max_length=MAX_FILE_CHARS,
        description=(
            "المقطع الأصلي الدقيق الذي يجب أن يظهر في الملف حرفياً كما هو. "
            "يجب أن يكون فريداً إلا إذا فُعّل replace_all."
        ),
    )
    new_text: str = Field(
        ...,
        max_length=MAX_FILE_CHARS,
        description="النص الجديد الذي سيحل محل old_text. يمكن تركه فارغاً لحذف المقطع.",
    )
    replace_all: bool = Field(
        default=False,
        description="إن كانت القيمة true تُستبدل جميع التكرارات المطابقة؛ الافتراضي false.",
    )

    @field_validator("old_text", "new_text")
    @classmethod
    def _text_only(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("النص يحتوي على محرف غير نصي (NUL) وغير مسموح به")
        return value


class FileEditTool(BaseTool):
    name: ClassVar[str] = "file_edit"
    title_ar: ClassVar[str] = "تعديل ملف"
    description_ar: ClassVar[str] = (
        "تعدّل ملفاً نصياً موجوداً داخل مجلد ملفات المعرفة المصرّح به عبر استبدال مقطع حرفي "
        "دقيق (old_text) بنص جديد (new_text). ترفض المقطع غير الموجود أو المتكرر دون تفعيل "
        "replace_all، وتحفظ نسخة احتياطية من الملف قبل التعديل، وتتوقف قبل كل تعديل لطلب "
        "موافقة المستخدم. استخدم أداة إنشاء الملف للملفات غير الموجودة."
    )
    category_ar: ClassVar[str] = "معرفة"
    permission_ar: ClassVar[str] = "تعديل ملفات موجودة داخل مجلد المعرفة بموافقة بشرية ونسخة احتياطية"
    risk_ar: ClassVar[str] = "عالٍ — تعديل ملفات محلية حساسة بموافقة بشرية"
    example_ar: ClassVar[str] = (
        "أضف فقرة جديدة إلى الملف company_overview.md بعد قسم المنتجات مع الحفاظ على بقية المحتوى."
    )
    args_model: ClassVar[type[BaseModel]] = FileEditArgs
    requires_approval: ClassVar[bool] = True
    approval_group_ar: ClassVar[str] = "ملفات المعرفة"

    def approval_reason(self, arguments: dict[str, Any]) -> str:
        raw_path = str(arguments.get("path") or "الملف المحدد").strip().replace("\\", "/") or "الملف المحدد"
        old_text = arguments.get("old_text")
        new_text = arguments.get("new_text")
        sizes = ""
        if isinstance(old_text, str) and isinstance(new_text, str):
            sizes = f" ({len(old_text)} حرفاً إلى {len(new_text)} حرفاً)"
        suffix = (
            " سيُستبدل كل تكرار للمقطع المحدد."
            if bool(arguments.get("replace_all"))
            else " سيُستبدل تطابق حرفي فريد فقط."
        )
        sensitive = (
            " تنبيه: اسم الملف يشير إلى ملف معرفة حساس محتمل، فراجع موضع التعديل بدقة."
            if looks_sensitive(raw_path)
            else ""
        )
        return (
            f"ستعدّل الأداة الملف الموجود «{raw_path}» داخل مجلد ملفات المعرفة{sizes}."
            f"{suffix}{sensitive} تُحفظ نسخة احتياطية من الملف قبل التعديل، "
            "ولن يُطبَّق أي تغيير قبل موافقتك."
        )

    async def run(self, args: FileEditArgs) -> dict[str, Any]:
        base, target, relative = resolve_inside_files_dir(args.path)
        if not target.exists():
            raise ToolInputError(
                f"الملف «{relative}» غير موجود. استخدم أداة إنشاء الملف لإنشائه أولاً."
            )
        if not target.is_file():
            raise ToolInputError(f"«{relative}» ليس ملفاً قابلاً للتعديل.")
        try:
            if target.stat().st_size > MAX_EDIT_RESULT_CHARS * 4:
                raise ToolInputError(
                    f"الملف «{relative}» أكبر من الحد المسموح لتعديل آمن؛ لم يُغيَّر شيء."
                )
            raw = target.read_bytes()
        except OSError as exc:
            raise ToolInputError(f"تعذّر قراءة الملف «{relative}».") from exc
        if b"\x00" in raw:
            raise ToolInputError(
                f"الملف «{relative}» ليس ملفاً نصياً قابلاً للتعديل بأمان؛ لم يُغيَّر شيء."
            )
        bom = raw.startswith(codecs.BOM_UTF8)
        try:
            text = raw.decode("utf-8-sig" if bom else "utf-8")
        except UnicodeDecodeError as exc:
            raise ToolInputError(
                f"تعذّر قراءة الملف «{relative}» بترميز UTF-8؛ لم يُغيَّر شيء."
            ) from exc

        if "\r\n" in text:
            newline = "\r\n"
        elif "\r" in text:
            newline = "\r"
        else:
            newline = "\n"
        original_norm = text.replace("\r\n", "\n").replace("\r", "\n")
        old_norm = args.old_text.replace("\r\n", "\n").replace("\r", "\n")
        new_norm = args.new_text.replace("\r\n", "\n").replace("\r", "\n")
        if not old_norm:
            raise ToolInputError("النص الأصلي المطلوب استبداله لا يمكن أن يكون فارغاً.")

        occurrences = original_norm.count(old_norm)
        if occurrences == 0:
            raise ToolInputError(
                f"النص المطلوب تعديله لم يُعثر عليه حرفياً في الملف «{relative}». "
                "اقرأ الملف أولاً ثم انسخ المقطع الأصلي كما هو دون تغيير."
            )
        if occurrences > 1 and not args.replace_all:
            raise ToolInputError(
                f"النص المطلوب تعديله يتكرر {occurrences} مرات في الملف «{relative}». "
                "أضف مزيداً من السياق المحيط ليكون المقطع فريداً، أو فعّل replace_all "
                "إن كنت تريد استبدال جميع التكرارات."
            )
        updated_norm = (
            original_norm.replace(old_norm, new_norm)
            if args.replace_all
            else original_norm.replace(old_norm, new_norm, 1)
        )
        if updated_norm == original_norm:
            raise ToolInputError("النص الجديد مطابق للنص الأصلي؛ لم يتغير شيء في الملف.")
        if len(updated_norm) > MAX_EDIT_RESULT_CHARS:
            raise ToolInputError(
                f"سيصبح حجم الملف أكبر من الحد المسموح ({MAX_EDIT_RESULT_CHARS} حرفاً)؛ لم يُعدَّل الملف."
            )

        updated_text = updated_norm.replace("\n", newline)
        payload = (codecs.BOM_UTF8 if bom else b"") + updated_text.encode("utf-8")
        write_backup(base, relative, raw)
        atomic_write_bytes(target, payload, relative)
        replacements = occurrences if args.replace_all else 1
        return {
            "file": relative,
            "action": "edited",
            "replacements": replacements,
            "char_count": len(updated_norm),
            "changed": True,
            "backup_created": True,
            "sensitive": looks_sensitive(relative),
            "source_ar": f"ملف المعرفة: {relative}",
            "note_ar": (
                "عُدِّل الملف داخل مجلد المعرفة بعد موافقة المستخدم، مع حفظ نسخة احتياطية "
                "من محتواه السابق."
            ),
        }
