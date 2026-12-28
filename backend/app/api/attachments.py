"""واجهة مرفقات المحادثة: رفع الملفات والصور، حذفها، وعرض الصور المرفقة."""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status

from ..attachments import (
    MAX_ATTACHMENT_BYTES,
    AttachmentError,
    delete_attachment,
    get_attachment_image,
    ingest_attachment,
)
from ..schemas import AttachmentOut

router = APIRouter(prefix="/api/attachments", tags=["المرفقات"])


@router.post(
    "",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="رفع مرفق محادثة (نص أو PDF أو Office أو صورة)",
)
async def api_upload_attachment(
    file: UploadFile = File(
        ...,
        description=(
            "ملف مرفق: صور PNG/JPEG/WebP/GIF أو PDF أو Word/Excel/PowerPoint "
            "أو نصوص وأكواد وCSV وJSON، بحد أقصى 20 ميجابايت."
        ),
    ),
) -> AttachmentOut:
    try:
        raw = await file.read(MAX_ATTACHMENT_BYTES + 1)
    finally:
        await file.close()
    try:
        return ingest_attachment(
            file.filename or "",
            raw,
            mime_type=file.content_type or "",
        )
    except AttachmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{attachment_id}/image", summary="عرض الصورة المرفقة")
def api_get_attachment_image(attachment_id: str) -> Response:
    loaded = get_attachment_image(attachment_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="الصورة المرفقة غير موجودة.")
    attachment, raw = loaded
    return Response(
        content=raw,
        media_type=attachment.mime_type or "application/octet-stream",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{attachment_id}", summary="حذف المرفق")
def api_delete_attachment(attachment_id: str) -> dict[str, str]:
    if not delete_attachment(attachment_id):
        raise HTTPException(status_code=404, detail="المرفق المطلوب غير موجود.")
    return {"message": "تم حذف المرفق."}
