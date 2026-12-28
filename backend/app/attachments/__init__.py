"""مرفقات المحادثة: استخراج النص من الملفات وحفظ الصور وإرسالها للنماذج."""
from .errors import AttachmentError
from .extractor import MAX_ATTACHMENT_CHARS, ExtractedAttachment, extract_attachment
from .service import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS_PER_RUN,
    MAX_TOTAL_ATTACHMENT_CHARS,
    delete_attachment,
    get_attachment,
    get_attachment_content,
    get_attachment_image,
    get_attachment_image_base64,
    ingest_attachment,
    prepare_message_with_attachments,
    prepare_task_with_attachments,
)

__all__ = [
    "AttachmentError",
    "ExtractedAttachment",
    "MAX_ATTACHMENT_BYTES",
    "MAX_ATTACHMENT_CHARS",
    "MAX_ATTACHMENTS_PER_RUN",
    "MAX_TOTAL_ATTACHMENT_CHARS",
    "delete_attachment",
    "extract_attachment",
    "get_attachment",
    "get_attachment_content",
    "get_attachment_image",
    "get_attachment_image_base64",
    "ingest_attachment",
    "prepare_message_with_attachments",
    "prepare_task_with_attachments",
]
