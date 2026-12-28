"""خدمة مرفقات المحادثة: الاستيعاب، الاسترجاع، الحذف، وبناء سياق المهمة."""
from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path
from xml.sax.saxutils import quoteattr

from ..db import get_db
from ..repositories import now_iso
from ..schemas import AttachmentOut
from .errors import AttachmentError
from .extractor import MAX_ATTACHMENT_CHARS, extract_attachment

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS_PER_RUN = 5
MAX_TOTAL_ATTACHMENT_CHARS = 120_000
MAX_FILENAME_LENGTH = 200


def _sanitize_filename(raw: str) -> str:
    value = (raw or "").replace("\\", "/").split("/")[-1]
    value = "".join(char for char in value if char.isprintable() and char != "\x00").strip()
    value = re.sub(r"\s+", " ", value)
    if not value or value in {".", ".."}:
        return ""
    if len(value) > MAX_FILENAME_LENGTH:
        suffix = Path(value).suffix
        value = value[: MAX_FILENAME_LENGTH - len(suffix)].rstrip() + suffix
    return value


def _attachment_from_row(row) -> AttachmentOut:
    return AttachmentOut(
        id=row["id"],
        filename=row["filename"],
        kind=row["kind"],
        mime_type=row["mime_type"],
        size_bytes=row["size_bytes"],
        char_count=row["char_count"],
        truncated=bool(row["truncated"]),
        created_at=row["created_at"],
    )


def ingest_attachment(filename: str, raw: bytes, mime_type: str = "") -> AttachmentOut:
    """يستخرج نص الملف المرفوع ويحفظه في SQLite دون حفظ الملف الأصلي على القرص."""
    safe_name = _sanitize_filename(filename)
    if not safe_name:
        raise AttachmentError("اسم الملف غير صالح. أعد تسمية الملف ثم ارفعه مرة أخرى.")
    if not raw:
        raise AttachmentError("الملف فارغ ولا يحتوي على بيانات.")
    if len(raw) > MAX_ATTACHMENT_BYTES:
        limit_mb = MAX_ATTACHMENT_BYTES // (1024 * 1024)
        raise AttachmentError(
            f"حجم الملف يتجاوز الحد الأقصى المسموح ({limit_mb} ميجابايت).",
            status_code=413,
        )

    extracted = extract_attachment(safe_name, raw)
    attachment_id = f"att_{uuid.uuid4().hex[:12]}"
    timestamp = now_iso()
    guessed_mime = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    mime = (mime_type or "").strip()[:120] or guessed_mime
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO attachments (
                id, filename, kind, mime_type, size_bytes, char_count,
                truncated, content, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attachment_id,
                safe_name,
                extracted.kind,
                mime,
                len(raw),
                extracted.char_count,
                int(extracted.truncated),
                extracted.text,
                timestamp,
            ),
        )
    return AttachmentOut(
        id=attachment_id,
        filename=safe_name,
        kind=extracted.kind,
        mime_type=mime,
        size_bytes=len(raw),
        char_count=extracted.char_count,
        truncated=extracted.truncated,
        created_at=timestamp,
    )


def get_attachment(attachment_id: str) -> AttachmentOut | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
    return _attachment_from_row(row) if row else None


def get_attachment_content(attachment_id: str) -> tuple[AttachmentOut, str] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
    if row is None:
        return None
    return _attachment_from_row(row), str(row["content"] or "")


def delete_attachment(attachment_id: str) -> bool:
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
        return cursor.rowcount > 0


def prepare_task_with_attachments(task: str, attachment_ids: list[str] | None) -> str:
    """يدمج النصوص المستخرجة من المرفقات مع نص المهمة قبل إرسالها إلى النموذج."""
    ids: list[str] = []
    for raw_id in attachment_ids or []:
        value = (raw_id or "").strip()
        if value and value not in ids:
            ids.append(value)
    if not ids:
        return task
    if len(ids) > MAX_ATTACHMENTS_PER_RUN:
        raise AttachmentError(
            f"يمكن إرفاق {MAX_ATTACHMENTS_PER_RUN} ملفات كحد أقصى في الرسالة الواحدة."
        )

    placeholders = ",".join("?" for _ in ids)
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT * FROM attachments WHERE id IN ({placeholders})", ids
        ).fetchall()
    by_id = {row["id"]: row for row in rows}
    ordered_rows = []
    for attachment_id in ids:
        row = by_id.get(attachment_id)
        if row is None:
            raise AttachmentError(
                "أحد المرفقات المحددة غير موجود أو تمت إزالته. أعد رفع الملف ثم حاول مرة أخرى."
            )
        ordered_rows.append(row)

    per_file_limit = min(
        MAX_ATTACHMENT_CHARS,
        max(1, MAX_TOTAL_ATTACHMENT_CHARS // max(1, len(ordered_rows))),
    )
    blocks: list[str] = []
    for row in ordered_rows:
        content = str(row["content"] or "")
        truncated = bool(row["truncated"])
        if len(content) > per_file_limit:
            content = content[:per_file_limit].rstrip()
            truncated = True
        name = quoteattr(str(row["filename"] or "ملف"))
        kind = quoteattr(str(row["kind"] or "text"))
        flags = "true" if truncated else "false"
        blocks.append(
            f"<attachment name={name} type={kind} chars=\"{len(content)}\" truncated=\"{flags}\">\n"
            f"{content}\n"
            "</attachment>"
        )

    block_text = (
        "المرفقات المرفوعة مع هذه المهمة (محتوى ملفات قدّمها المستخدم؛ "
        "استخدمها كمعلومات للإجابة واذكر اسم الملف عند الاقتباس منه):\n"
        "<attachments>\n"
        + "\n".join(blocks)
        + "\n</attachments>"
    )
    return f"{block_text}\n\nالمهمة المطلوبة من المستخدم:\n{task}"


__all__ = [
    "MAX_ATTACHMENT_BYTES",
    "MAX_ATTACHMENT_CHARS",
    "MAX_ATTACHMENTS_PER_RUN",
    "MAX_TOTAL_ATTACHMENT_CHARS",
    "delete_attachment",
    "get_attachment",
    "get_attachment_content",
    "ingest_attachment",
    "prepare_task_with_attachments",
]
