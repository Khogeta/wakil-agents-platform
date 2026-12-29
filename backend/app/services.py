"""خدمات التطبيق: تنفيذ مهمة وكيل وحفظ نتيجتها في السجل واستئناف التنفيذ بعد الموافقة."""
from __future__ import annotations

import logging

from .attachments import prepare_message_with_attachments
from .monitoring.langfuse import maybe_auto_export_run
from .repositories import (
    create_run,
    get_agent,
    get_recent_memory_runs,
    get_run_state,
    update_run_state,
)
from .runtime import execute_agent
from .runtime.graph import AgentExecutionResult, _trace
from .schemas import AgentOut, RunApprovalIn, RunOut

logger = logging.getLogger("wakil.services")


async def _maybe_export_to_langfuse(run: RunOut) -> None:
    try:
        await maybe_auto_export_run(run)
    except Exception:
        logger.exception("Langfuse export failed for run %s", run.id)


class AgentNotFoundError(Exception):
    def __init__(self, message: str = "الوكيل المطلوب غير موجود.") -> None:
        super().__init__(message)
        self.message = message


class RunNotFoundError(Exception):
    def __init__(self, message: str = "التنفيذ المطلوب غير موجود في السجل.") -> None:
        super().__init__(message)
        self.message = message


class RunApprovalError(Exception):
    """طلب موافقة على تنفيذ لا ينتظر موافقة بشرية حالياً."""

    def __init__(
        self,
        message: str = "هذا التنفيذ لا ينتظر موافقة بشرية حالياً. ربما تم اتخاذ القرار مسبقاً.",
    ) -> None:
        super().__init__(message)
        self.message = message


def _record_result(
    agent: AgentOut,
    task: str,
    result: AgentExecutionResult,
    *,
    workflow_run_id: int | None = None,
    workflow_step_index: int | None = None,
) -> RunOut:
    return create_run(
        agent=agent,
        task=task,
        status=result.status,
        final_output=result.final_output,
        error=result.error,
        steps=result.steps,
        llm_calls=result.llm_calls,
        tool_calls=result.tool_calls,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=result.cost_usd,
        duration_ms=result.duration_ms,
        pending_approval=result.pending_approval,
        internal_state=result.internal_state,
        workflow_run_id=workflow_run_id,
        workflow_step_index=workflow_step_index,
    )


async def execute_and_record(
    agent_id: str,
    task: str,
    *,
    attachment_ids: list[str] | None = None,
    workflow_run_id: int | None = None,
    workflow_step_index: int | None = None,
) -> RunOut:
    """يشغّل الوكيل عبر LangGraph ثم يحفظ أثر التنفيذ كاملاً، ناجحاً كان أو فاشلاً أو منتظراً للموافقة."""
    agent = get_agent(agent_id)
    if agent is None:
        raise AgentNotFoundError()
    user_content, images = prepare_message_with_attachments(task, attachment_ids)
    memory_runs = []
    if agent.memory_enabled:
        memory_runs = get_recent_memory_runs(
            agent.id,
            agent.memory_window,
            unlimited=bool(agent.unlimited_memory),
        )
    result = await execute_agent(
        agent,
        task,
        memory_runs=memory_runs,
        user_content=user_content,
        images=images,
    )
    run = _record_result(
        agent,
        task,
        result,
        workflow_run_id=workflow_run_id,
        workflow_step_index=workflow_step_index,
    )
    await _maybe_export_to_langfuse(run)
    return run


async def decide_run_approval(run_id: int, payload: RunApprovalIn) -> RunOut:
    """يوافق على أداة حساسة (خارجية أو محلية) أو يرفضها ثم يستأنف نفس التنفيذ ويحدّث سجله."""
    loaded = get_run_state(run_id)
    if loaded is None:
        raise RunNotFoundError()
    run, internal_state = loaded
    if (
        run.status != "awaiting_approval"
        or internal_state is None
        or run.pending_approval is None
    ):
        raise RunApprovalError()

    agent = get_agent(run.agent_id)
    if agent is None:
        steps = [dict(step) for step in (internal_state.get("steps") or run.steps)]
        message = "تعذّر استئناف التنفيذ لأن الوكيل المرتبط بهذا التنفيذ لم يعد موجوداً."
        steps.append(
            _trace(
                kind="error",
                title="تعذّر استئناف التنفيذ",
                detail=message,
                status="error",
                duration_ms=0,
                step_index=len(steps),
            )
        )
        updated = update_run_state(
            run.id,
            status="failed",
            final_output="",
            error=message,
            steps=steps,
            llm_calls=run.llm_calls,
            tool_calls=run.tool_calls,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            cost_usd=run.cost_usd,
            duration_ms=run.duration_ms,
            pending_approval=None,
            internal_state=None,
        )
        assert updated is not None
        await _maybe_export_to_langfuse(updated)
        return updated

    pending = run.pending_approval
    note = (payload.note or "").strip()[:500]
    decisions = {
        pending.tool_call_id: {
            "decision": payload.decision,
            "note": note,
        }
    }
    result = await execute_agent(
        agent,
        run.task,
        resume_state=internal_state,
        approval_decisions=decisions,
        elapsed_offset_ms=run.duration_ms,
    )
    updated = update_run_state(
        run.id,
        status=result.status,
        final_output=result.final_output,
        error=result.error,
        steps=result.steps,
        llm_calls=result.llm_calls,
        tool_calls=result.tool_calls,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=result.cost_usd,
        duration_ms=result.duration_ms,
        pending_approval=result.pending_approval,
        internal_state=result.internal_state,
    )
    assert updated is not None
    await _maybe_export_to_langfuse(updated)
    return updated
