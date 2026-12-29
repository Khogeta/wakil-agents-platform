"""واجهة التدفقات متعددة الوكلاء: التعريفات، التشغيل، نقاط الحفظ، والموافقات."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from ..attachments import AttachmentError
from ..repositories import get_agent
from ..schemas import (
    ChatOrchestrationCreate,
    RunApprovalIn,
    WorkflowCreate,
    WorkflowOut,
    WorkflowRunCreate,
    WorkflowRunOut,
    WorkflowUpdate,
)
from ..workflows import (
    WorkflowConfigError,
    WorkflowNotFoundError,
    WorkflowRunNotFoundError,
    WorkflowStateError,
    create_workflow,
    decide_workflow_approval,
    delete_workflow,
    get_workflow,
    get_workflow_run,
    list_workflow_runs,
    list_workflows,
    resume_workflow_run,
    run_chat_orchestration,
    run_workflow,
    update_workflow,
)

router = APIRouter(prefix="/api/workflows", tags=["التدفقات"])
runs_router = APIRouter(prefix="/api/workflow-runs", tags=["التدفقات"])
orchestrations_router = APIRouter(prefix="/api/orchestrations", tags=["التنسيق متعدد الوكلاء"])


def _validate_workflow_agents(supervisor_id: str, member_ids: list[str]) -> None:
    if get_agent(supervisor_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="الوكيل المشرف المحدد غير موجود. اختر وكيلاً متاحاً من مساحة العمل.",
        )
    missing = [agent_id for agent_id in member_ids if get_agent(agent_id) is None]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="بعض الوكلاء المختارين ضمن فريق التنفيذ غير موجودين. حدّث القائمة ثم أعد المحاولة.",
        )
    if supervisor_id in member_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="لا يمكن أن يكون المشرف ضمن فريق التنفيذ؛ اختر وكيلاً مشرفاً منفصلاً.",
        )


@router.get("", response_model=list[WorkflowOut], summary="عرض جميع التدفقات متعددة الوكلاء")
def api_list_workflows() -> list[WorkflowOut]:
    return list_workflows()


@router.post(
    "",
    response_model=WorkflowOut,
    status_code=status.HTTP_201_CREATED,
    summary="إنشاء تدفق متعدد الوكلاء",
)
def api_create_workflow(payload: WorkflowCreate) -> WorkflowOut:
    _validate_workflow_agents(payload.supervisor_id, payload.member_ids)
    return create_workflow(payload)


@router.get("/{workflow_id}", response_model=WorkflowOut, summary="عرض تدفق واحد")
def api_get_workflow(workflow_id: str) -> WorkflowOut:
    workflow = get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="التدفق المطلوب غير موجود.")
    return workflow


@router.patch("/{workflow_id}", response_model=WorkflowOut, summary="تعديل إعدادات تدفق")
def api_update_workflow(workflow_id: str, payload: WorkflowUpdate) -> WorkflowOut:
    existing = get_workflow(workflow_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="التدفق المطلوب غير موجود.")
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    supervisor_id = str(data.get("supervisor_id", existing.supervisor_id))
    member_ids = list(data.get("member_ids", existing.member_ids))
    _validate_workflow_agents(supervisor_id, member_ids)
    updated = update_workflow(workflow_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="التدفق المطلوب غير موجود.")
    return updated


@router.delete("/{workflow_id}", summary="حذف تدفق")
def api_delete_workflow(workflow_id: str) -> dict[str, str]:
    existing = get_workflow(workflow_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="التدفق المطلوب غير موجود.")
    delete_workflow(workflow_id)
    return {
        "message": "تم حذف التدفق. سجل عمليات تشغيله السابقة يبقى محفوظاً في صفحة التدفقات."
    }


@router.post(
    "/{workflow_id}/runs",
    response_model=WorkflowRunOut,
    status_code=status.HTTP_201_CREATED,
    summary="تشغيل تدفق متعدد الوكلاء على مهمة",
)
async def api_run_workflow(workflow_id: str, payload: WorkflowRunCreate) -> WorkflowRunOut:
    try:
        return await run_workflow(workflow_id, payload.task)
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except WorkflowConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc


@orchestrations_router.post(
    "",
    response_model=WorkflowRunOut,
    status_code=status.HTTP_201_CREATED,
    summary="تشغيل مهمة تنسيق متعددة الوكلاء مباشرة من المحادثة",
)
async def api_run_chat_orchestration(payload: ChatOrchestrationCreate) -> WorkflowRunOut:
    try:
        return await run_chat_orchestration(
            payload.supervisor_id,
            payload.member_ids,
            payload.task,
            attachment_ids=payload.attachment_ids,
        )
    except WorkflowConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc
    except AttachmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@runs_router.get("", response_model=list[WorkflowRunOut], summary="سجل عمليات تشغيل التدفقات")
def api_list_workflow_runs(
    workflow_id: str | None = Query(default=None, description="تصفية حسب التدفق"),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[WorkflowRunOut]:
    return list_workflow_runs(workflow_id=workflow_id, limit=limit)


@runs_router.get("/{run_id}", response_model=WorkflowRunOut, summary="تفاصيل عملية تشغيل تدفق")
def api_get_workflow_run(run_id: int) -> WorkflowRunOut:
    run = get_workflow_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="عملية تشغيل التدفق المطلوبة غير موجودة.")
    return run


@runs_router.post(
    "/{run_id}/resume",
    response_model=WorkflowRunOut,
    summary="استئناف عملية تدفق من آخر نقطة حفظ",
)
async def api_resume_workflow_run(run_id: int) -> WorkflowRunOut:
    try:
        return await resume_workflow_run(run_id)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc


@runs_router.post(
    "/{run_id}/approval",
    response_model=WorkflowRunOut,
    summary="الموافقة على أداة حساسة داخل مهمة فرعية ثم متابعة التدفق",
)
async def api_decide_workflow_approval(run_id: int, payload: RunApprovalIn) -> WorkflowRunOut:
    try:
        return await decide_workflow_approval(run_id, payload)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except WorkflowStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
