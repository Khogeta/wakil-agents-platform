"""نقاط النهاية الخاصة بتنفيذ المهام وسجل التنفيذ والموافقة البشرية على الأدوات الحساسة."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status

from ..attachments import AttachmentError
from ..repositories import clear_run_feedback, get_run, list_runs, set_run_feedback
from ..schemas import RunApprovalIn, RunCreate, RunFeedbackIn, RunListOut, RunOut
from ..services import (
    AgentNotFoundError,
    RunApprovalError,
    RunNotFoundError,
    decide_run_approval,
    execute_and_record,
)

router = APIRouter(prefix="/api/runs", tags=["التنفيذ"])


@router.post("", response_model=RunOut, status_code=status.HTTP_201_CREATED, summary="تشغيل وكيل على مهمة")
async def api_create_run(payload: RunCreate) -> RunOut:
    try:
        return await execute_and_record(
            payload.agent_id,
            payload.task,
            attachment_ids=payload.attachment_ids,
        )
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except AttachmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=RunListOut, summary="سجل التنفيذ")
def api_list_runs(
    agent_id: str | None = Query(default=None, description="تصفية حسب الوكيل"),
    status_filter: Literal["completed", "failed", "awaiting_approval"] | None = Query(
        default=None,
        alias="status",
        description="تصفية حسب الحالة",
    ),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> RunListOut:
    items, total = list_runs(agent_id=agent_id, status=status_filter, limit=limit, offset=offset)
    return RunListOut(items=items, total=total, limit=limit, offset=offset)


@router.get("/{run_id}", response_model=RunOut, summary="تفاصيل تنفيذ واحد")
def api_get_run(run_id: int) -> RunOut:
    run = get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="التنفيذ المطلوب غير موجود في السجل.")
    return run


@router.post(
    "/{run_id}/approval",
    response_model=RunOut,
    summary="الموافقة على استدعاء أداة حساسة (خارجية أو محلية) أو رفضه ثم استئناف التنفيذ",
)
async def api_run_approval(run_id: int, payload: RunApprovalIn) -> RunOut:
    try:
        return await decide_run_approval(run_id, payload)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except RunApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.put(
    "/{run_id}/feedback",
    response_model=RunOut,
    summary="تقييم جودة إجابة تنفيذ (إعجاب أو عدم إعجاب مع ملاحظة اختيارية)",
)
def api_run_feedback(run_id: int, payload: RunFeedbackIn) -> RunOut:
    updated = set_run_feedback(run_id, payload.rating, payload.note)
    if updated is None:
        raise HTTPException(status_code=404, detail="التنفيذ المطلوب غير موجود.")
    return updated


@router.delete(
    "/{run_id}/feedback",
    response_model=RunOut,
    summary="مسح تقييم الجودة عن تنفيذ",
)
def api_clear_run_feedback(run_id: int) -> RunOut:
    updated = clear_run_feedback(run_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="التنفيذ المطلوب غير موجود.")
    return updated
