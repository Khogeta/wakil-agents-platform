"""نقاط النهاية الخاصة بمرفقات المحادثة: الرفع واستخراج النص، والحذف."""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from ..attachments import (
    MAX_ATTACHMENT_BYTES,
    AttachmentError,
    delete_attachment,
    ingest_attachment,
)
from ..schemas import AttachmentOut

router = APIRouter(prefix="/api/attachments", tags=["المرفقات"])


@router.post(
    "",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="رفع مرفق للمحادثة واستخراج نصه لاستخدامه في المهمة",
)
async def api_upload_attachment(
    file: UploadFile = File(
        ...,
        description="أي ملف نصي أو PDF أو Word/Excel/PowerPoint بحجم أقصى 20 ميجابايت.",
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


@router.delete("/{attachment_id}", summary="حذف مرفق محادثة")
def api_delete_attachment(attachment_id: str) -> dict[str, str]:
    if not delete_attachment(attachment_id):
        raise HTTPException(status_code=404, detail="المرفق المطلوب غير موجود.")
    return {"message": "تم حذف المرفق."}
