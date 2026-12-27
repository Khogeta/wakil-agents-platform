"""نقاط النهاية الخاصة بالمستندات: الرفع، القائمة، الحذف، والبحث الدلالي."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from ..documents import (
    DocumentError,
    delete_document,
    ingest_document,
    list_documents,
    search_documents,
)
from ..documents.service import MAX_UPLOAD_BYTES
from ..schemas import DocumentOut, DocumentSearchIn, DocumentSearchOut

router = APIRouter(prefix="/api/documents", tags=["المستندات"])


@router.get("", response_model=list[DocumentOut], summary="قائمة المستندات المرفوعة")
def api_list_documents() -> list[DocumentOut]:
    return list_documents()


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="رفع مستند PDF أو CSV وتحليله وفهرسته دلالياً",
)
async def api_upload_document(
    file: UploadFile = File(..., description="ملف PDF أو CSV بحجم أقصى 15 ميجابايت."),
    title: str | None = Form(default=None, description="عنوان اختياري يظهر في الواجهة والمراجع."),
) -> DocumentOut:
    try:
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    try:
        return ingest_document(
            file.filename or "",
            raw,
            title=title,
            mime_type=file.content_type or "",
        )
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/search", response_model=DocumentSearchOut, summary="بحث دلالي موثّق بالمصادر في المستندات")
def api_search_documents(payload: DocumentSearchIn) -> DocumentSearchOut:
    try:
        return search_documents(payload.query, payload.top_k)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete("/{document_id}", summary="حذف مستند ومقاطعه وفهرسه")
def api_delete_document(document_id: str) -> dict[str, str]:
    if not delete_document(document_id):
        raise HTTPException(status_code=404, detail="المستند المطلوب غير موجود.")
    return {"message": "تم حذف المستند ومقاطعه من فهرس البحث."}
