"""خدمة التدفقات متعددة الوكلاء: التخطيط، التوزيع، نقاط الحفظ، الاستئناف، والموافقات."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from ..attachments import AttachmentError, prepare_message_with_attachments
from ..db import get_db
from ..repositories import get_agent, get_run, now_iso
from ..schemas import (
    RunApprovalIn,
    RunOut,
    WorkflowRunOut,
    WorkflowTaskPlanOut,
)
from ..services import (
    RunApprovalError,
    RunNotFoundError,
    decide_run_approval,
    execute_and_record,
)
from .planner import (
    PlanOutcome,
    SynthesisOutcome,
    WorkflowPlanningError,
    WorkflowSynthesisError,
    build_plan,
    synthesize,
)
from .repository import get_workflow

logger = logging.getLogger("wakil.workflows")

CHAT_ORCHESTRATION_WORKFLOW_ID = "chat-orchestration"
CHAT_ORCHESTRATION_NAME = "تنسيق متعدد الوكلاء"
CHAT_ORCHESTRATION_MAX_SUBTASKS = 4


class WorkflowNotFoundError(Exception):
    def __init__(self, message: str = "التدفق المطلوب غير موجود.") -> None:
        super().__init__(message)
        self.message = message


class WorkflowRunNotFoundError(Exception):
    def __init__(self, message: str = "عملية تشغيل التدفق المطلوبة غير موجودة.") -> None:
        super().__init__(message)
        self.message = message


class WorkflowConfigError(Exception):
    """إعداد التدفق غير صالح للتشغيل (مثل حذف المشرف أو كل أعضاء الفريق)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class WorkflowStateError(Exception):
    """طلب استئناف أو موافقة في حالة لا تسمح بذلك."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ------------------------------- أدوات الحالة -------------------------------


def _load_raw_run(run_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def _load_state(raw: dict[str, Any]) -> dict[str, Any]:
    try:
        state = json.loads(raw.get("state") or "{}")
    except (TypeError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("plan", [])
    state.setdefault("next_index", 0)
    state.setdefault("supervisor_metrics", {})
    state.setdefault("tracked_run_ids", [])
    return state


def _elapsed_ms(created_at: str) -> int:
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return 0
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - created.astimezone(timezone.utc)
    return max(0, int(delta.total_seconds() * 1000))


def _add_supervisor_metrics(state: dict[str, Any], outcome: PlanOutcome | SynthesisOutcome) -> None:
    metrics = state.setdefault("supervisor_metrics", {})
    metrics["llm_calls"] = int(metrics.get("llm_calls") or 0) + int(outcome.llm_calls or 0)
    metrics["input_tokens"] = int(metrics.get("input_tokens") or 0) + int(
        outcome.input_tokens or 0
    )
    metrics["output_tokens"] = int(metrics.get("output_tokens") or 0) + int(
        outcome.output_tokens or 0
    )
    metrics["cost_usd"] = round(
        float(metrics.get("cost_usd") or 0.0) + float(outcome.cost_usd or 0.0), 8
    )


def _aggregate_metrics(state: dict[str, Any]) -> dict[str, Any]:
    sup = state.get("supervisor_metrics") or {}
    totals = {
        "llm_calls": int(sup.get("llm_calls") or 0),
        "tool_calls": 0,
        "input_tokens": int(sup.get("input_tokens") or 0),
        "output_tokens": int(sup.get("output_tokens") or 0),
        "cost_usd": float(sup.get("cost_usd") or 0.0),
    }
    tracked = state.get("tracked_run_ids") or []
    if not isinstance(tracked, list):
        tracked = []
    for raw_run_id in tracked:
        try:
            run = get_run(int(raw_run_id))
        except (TypeError, ValueError):
            run = None
        if run is None:
            continue
        totals["llm_calls"] += int(run.llm_calls or 0)
        totals["tool_calls"] += int(run.tool_calls or 0)
        totals["input_tokens"] += int(run.input_tokens or 0)
        totals["output_tokens"] += int(run.output_tokens or 0)
        totals["cost_usd"] += float(run.cost_usd or 0.0)
    totals["cost_usd"] = round(totals["cost_usd"], 8)
    return totals


def _persist(
    run_id: int,
    *,
    status: str,
    stage: str,
    final_output: str,
    error: str | None,
    state: dict[str, Any],
    pending_run_id: int | None = None,
    pending_step_index: int | None = None,
) -> dict[str, Any]:
    raw_existing = _load_raw_run(run_id)
    created_at = raw_existing["created_at"] if raw_existing else now_iso()
    metrics = _aggregate_metrics(state)
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            UPDATE workflow_runs SET
                status = ?, stage = ?, final_output = ?, error = ?, state = ?,
                pending_run_id = ?, pending_step_index = ?,
                llm_calls = ?, tool_calls = ?, input_tokens = ?, output_tokens = ?,
                cost_usd = ?, duration_ms = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                status,
                stage,
                final_output,
                error,
                json.dumps(state, ensure_ascii=False, default=str),
                pending_run_id,
                pending_step_index,
                metrics["llm_calls"],
                metrics["tool_calls"],
                metrics["input_tokens"],
                metrics["output_tokens"],
                metrics["cost_usd"],
                _elapsed_ms(created_at),
                timestamp,
                run_id,
            ),
        )
    updated = _load_raw_run(run_id)
    assert updated is not None
    return updated


def _to_out(raw: dict[str, Any]) -> WorkflowRunOut:
    state = _load_state(raw)
    plan_raw = state.get("plan") if isinstance(state.get("plan"), list) else []
    plan: list[WorkflowTaskPlanOut] = []
    for position, item in enumerate(plan_raw):
        if not isinstance(item, dict):
            continue
        step_status = str(item.get("status") or "pending")
        if step_status not in {"pending", "awaiting_approval", "completed", "failed"}:
            step_status = "pending"
        raw_run_id = item.get("run_id")
        try:
            run_id = int(raw_run_id) if raw_run_id is not None else None
        except (TypeError, ValueError):
            run_id = None
        plan.append(
            WorkflowTaskPlanOut(
                index=int(item.get("index", position)),
                title=str(item.get("title") or f"مهمة {position + 1}"),
                subtask=str(item.get("subtask") or ""),
                agent_id=str(item.get("agent_id") or ""),
                agent_name=str(item.get("agent_name") or "وكيل"),
                rationale=str(item.get("rationale") or ""),
                status=step_status,  # type: ignore[arg-type]
                run_id=run_id,
                output=str(item.get("output") or ""),
                error=str(item["error"]) if item.get("error") else None,
            )
        )
    pending_run_id = raw.get("pending_run_id")
    pending_approval = None
    if pending_run_id:
        pending_run = get_run(int(pending_run_id))
        if pending_run is not None and pending_run.status == "awaiting_approval":
            pending_approval = pending_run.pending_approval
    status = str(raw.get("status") or "running")
    if status not in {"running", "completed", "failed", "awaiting_approval"}:
        status = "running"
    origin = str(raw.get("origin") or "workflow")
    if origin not in {"workflow", "chat"}:
        origin = "workflow"
    return WorkflowRunOut(
        id=int(raw["id"]),
        workflow_id=str(raw["workflow_id"]),
        workflow_name=str(raw["workflow_name"]),
        origin=origin,  # type: ignore[arg-type]
        supervisor_id=str(raw["supervisor_id"]),
        supervisor_name=str(raw["supervisor_name"]),
        task=str(raw["task"]),
        status=status,  # type: ignore[arg-type]
        stage=str(raw.get("stage") or ""),
        final_output=str(raw.get("final_output") or ""),
        error=raw.get("error"),
        plan=plan,
        total_steps=len(plan),
        completed_steps=sum(1 for step in plan if step.status == "completed"),
        current_step_index=int(state.get("next_index") or 0),
        pending_run_id=int(pending_run_id) if pending_run_id else None,
        pending_step_index=(
            int(raw["pending_step_index"]) if raw.get("pending_step_index") is not None else None
        ),
        pending_approval=pending_approval,
        resumable=status in {"failed", "running", "awaiting_approval"},
        llm_calls=int(raw.get("llm_calls") or 0),
        tool_calls=int(raw.get("tool_calls") or 0),
        input_tokens=int(raw.get("input_tokens") or 0),
        output_tokens=int(raw.get("output_tokens") or 0),
        cost_usd=float(raw.get("cost_usd") or 0.0),
        duration_ms=int(raw.get("duration_ms") or 0),
        created_at=str(raw["created_at"]),
        updated_at=str(raw["updated_at"]),
    )


def get_workflow_run(run_id: int) -> WorkflowRunOut | None:
    raw = _load_raw_run(run_id)
    return _to_out(raw) if raw else None


def list_workflow_runs(
    workflow_id: str | None = None,
    limit: int = 30,
) -> list[WorkflowRunOut]:
    with get_db() as conn:
        if workflow_id:
            rows = conn.execute(
                "SELECT id FROM workflow_runs WHERE workflow_id = ? ORDER BY id DESC LIMIT ?",
                (workflow_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id FROM workflow_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    items: list[WorkflowRunOut] = []
    for row in rows:
        raw = _load_raw_run(int(row["id"]))
        if raw is not None:
            items.append(_to_out(raw))
    return items


def _fail(
    run_id: int,
    state: dict[str, Any],
    message: str,
    *,
    stage: str = "failed",
) -> WorkflowRunOut:
    state["stage"] = stage
    raw = _persist(
        run_id,
        status="failed",
        stage=stage,
        final_output=str(state.get("final_output") or ""),
        error=message,
        state=state,
        pending_run_id=None,
        pending_step_index=None,
    )
    return _to_out(raw)


# ------------------------------- التنفيذ والاستئناف -------------------------------


async def _advance(run_id: int) -> WorkflowRunOut:
    raw = _load_raw_run(run_id)
    if raw is None:
        raise WorkflowRunNotFoundError()
    state = _load_state(raw)
    if raw.get("status") == "completed" or state.get("stage") == "completed":
        return _to_out(raw)

    workflow_snapshot = state.get("workflow") if isinstance(state.get("workflow"), dict) else {}
    task = str(raw["task"])
    workflow_name = str(raw["workflow_name"])
    supervisor_id = str(raw["supervisor_id"])
    member_ids = [
        str(item)
        for item in (workflow_snapshot.get("member_ids") or [])
        if isinstance(item, str) and item
    ]
    if not member_ids:
        with get_db() as conn:
            row = conn.execute(
                "SELECT member_ids FROM workflows WHERE id = ?", (raw["workflow_id"],)
            ).fetchone()
        if row:
            try:
                member_ids = [str(item) for item in json.loads(row["member_ids"] or "[]")]
            except (TypeError, ValueError):
                member_ids = []
    max_subtasks = int(workflow_snapshot.get("max_subtasks") or 4)
    attachment_ids = [
        str(item)
        for item in (state.get("attachment_ids") or [])
        if isinstance(item, str) and item
    ]
    planning_task = task
    if attachment_ids:
        try:
            planning_task, _ = prepare_message_with_attachments(task, attachment_ids)
        except AttachmentError:
            # قد تُحذف المرفقات بعد بدء التنسيق؛ نكمل بالمهمة النصية الأصلية.
            planning_task = task

    # 1) مرحلة التخطيط: تُحفظ الخطة كنقطة استئناف قبل أي مهمة فرعية.
    if not state.get("plan"):
        supervisor = get_agent(supervisor_id)
        if supervisor is None:
            return _fail(
                run_id,
                state,
                "الوكيل المشرف لهذا التدفق لم يعد موجوداً. أعد اختيار مشرف للتدفق ثم أعد المحاولة.",
            )
        members = [
            agent
            for agent_id in member_ids
            if (agent := get_agent(agent_id)) is not None and agent.id != supervisor.id
        ]
        if not members:
            return _fail(
                run_id,
                state,
                "لا يوجد وكلاء متاحون في فريق هذا التدفق. تأكد من أن أعضاء الفريق ما زالوا موجودين.",
            )
        try:
            outcome = await build_plan(supervisor, members, planning_task, max_subtasks)
        except WorkflowPlanningError as exc:
            return _fail(run_id, state, exc.message)
        state["plan"] = [
            {
                "index": index,
                "title": planned.title,
                "subtask": planned.subtask,
                "agent_id": planned.agent_id,
                "agent_name": planned.agent_name,
                "rationale": planned.rationale,
                "status": "pending",
                "run_id": None,
                "output": "",
                "error": None,
            }
            for index, planned in enumerate(outcome.tasks)
        ]
        state["next_index"] = 0
        state["stage"] = "executing"
        _add_supervisor_metrics(state, outcome)
        raw = _persist(
            run_id,
            status="running",
            stage="executing",
            final_output="",
            error=None,
            state=state,
        )

    # 2) تنفيذ المهام الفرعية واحدة تلو الأخرى مع حفظ نقطة بعد كل مهمة.
    plan: list[dict[str, Any]] = state["plan"]
    next_index = int(state.get("next_index") or 0)
    while next_index < len(plan):
        step = plan[next_index]
        step_status = str(step.get("status") or "pending")

        if step_status == "completed":
            next_index += 1
            state["next_index"] = next_index
            continue

        if step_status == "awaiting_approval" and step.get("run_id"):
            member_run = get_run(int(step["run_id"]))
            if member_run is not None and member_run.status == "awaiting_approval":
                state["stage"] = "awaiting_approval"
                state["next_index"] = next_index
                raw = _persist(
                    run_id,
                    status="awaiting_approval",
                    stage="awaiting_approval",
                    final_output="",
                    error=None,
                    state=state,
                    pending_run_id=member_run.id,
                    pending_step_index=next_index,
                )
                return _to_out(raw)
            if member_run is not None and member_run.status == "completed":
                step["status"] = "completed"
                step["output"] = member_run.final_output
                step["error"] = None
                next_index += 1
                state["next_index"] = next_index
                state["stage"] = "executing"
                raw = _persist(
                    run_id,
                    status="running",
                    stage="executing",
                    final_output="",
                    error=None,
                    state=state,
                )
                continue
            error = (
                member_run.error
                if member_run is not None and member_run.error
                else "لم يكتمل تنفيذ الوكيل المرتبط بهذه المهمة الفرعية."
            )
            step["status"] = "failed"
            step["error"] = error
            return _fail(
                run_id,
                state,
                f"فشلت المهمة الفرعية «{step.get('title')}» عند الوكيل "
                f"«{step.get('agent_name')}»: {error}",
            )

        # حالة pending أو failed (إعادة محاولة عند الاستئناف من نقطة الحفظ).
        agent = get_agent(str(step.get("agent_id") or ""))
        if agent is None:
            error = (
                f"الوكيل «{step.get('agent_name')}» لم يعد موجوداً في مساحة العمل. "
                "عدّل التدفق أو أعد المهمة بوكيل آخر."
            )
            step["status"] = "failed"
            step["error"] = error
            return _fail(run_id, state, error)

        member_run: RunOut = await execute_and_record(
            agent.id,
            str(step.get("subtask") or task),
            attachment_ids=attachment_ids or None,
            workflow_run_id=run_id,
            workflow_step_index=int(step.get("index", next_index)),
        )
        step["run_id"] = member_run.id
        tracked = state.setdefault("tracked_run_ids", [])
        if member_run.id not in tracked:
            tracked.append(member_run.id)

        if member_run.status == "completed":
            step["status"] = "completed"
            step["output"] = member_run.final_output
            step["error"] = None
            next_index += 1
            state["next_index"] = next_index
            state["stage"] = "executing"
            raw = _persist(
                run_id,
                status="running",
                stage="executing",
                final_output="",
                error=None,
                state=state,
            )
            continue

        if member_run.status == "awaiting_approval":
            step["status"] = "awaiting_approval"
            step["output"] = ""
            step["error"] = None
            state["stage"] = "awaiting_approval"
            state["next_index"] = next_index
            raw = _persist(
                run_id,
                status="awaiting_approval",
                stage="awaiting_approval",
                final_output="",
                error=None,
                state=state,
                pending_run_id=member_run.id,
                pending_step_index=next_index,
            )
            return _to_out(raw)

        error = member_run.error or "فشل تنفيذ الوكيل دون رسالة خطأ."
        step["status"] = "failed"
        step["output"] = ""
        step["error"] = error
        state["next_index"] = next_index
        return _fail(
            run_id,
            state,
            f"فشلت المهمة الفرعية «{step.get('title')}» عند الوكيل "
            f"«{step.get('agent_name')}»: {error}",
        )

    # 3) التجميع النهائي عبر وكيل المشرف بعد اكتمال جميع المهام.
    if not all(str(step.get("status")) == "completed" for step in plan):
        return _fail(run_id, state, "تعذّر إكمال التدفق لأن بعض المهام الفرعية غير مكتملة.")
    supervisor = get_agent(supervisor_id)
    if supervisor is None:
        return _fail(
            run_id,
            state,
            "الوكيل المشرف لم يعد موجوداً، لذا تعذّر تجميع الإجابة النهائية.",
        )
    results = [
        {
            "title": str(step.get("title") or ""),
            "agent_name": str(step.get("agent_name") or ""),
            "output": str(step.get("output") or ""),
        }
        for step in plan
    ]
    try:
        outcome = await synthesize(supervisor, workflow_name, task, results)
    except WorkflowSynthesisError as exc:
        return _fail(run_id, state, exc.message)
    _add_supervisor_metrics(state, outcome)
    state["final_output"] = outcome.content
    state["stage"] = "completed"
    raw = _persist(
        run_id,
        status="completed",
        stage="completed",
        final_output=outcome.content,
        error=None,
        state=state,
    )
    return _to_out(raw)


async def run_workflow(workflow_id: str, task: str) -> WorkflowRunOut:
    workflow = get_workflow(workflow_id)
    if workflow is None:
        raise WorkflowNotFoundError()
    supervisor = get_agent(workflow.supervisor_id)
    if supervisor is None:
        raise WorkflowConfigError(
            f"الوكيل المشرف «{workflow.supervisor_name}» لم يعد موجوداً. اختر مشرفاً آخر للتدفق."
        )
    members = [
        agent
        for agent_id in workflow.member_ids
        if (agent := get_agent(agent_id)) is not None and agent.id != supervisor.id
    ]
    if not members:
        raise WorkflowConfigError(
            "لا يوجد وكلاء متاحون في فريق هذا التدفق. أضف وكيلاً واحداً على الأقل ثم أعد المحاولة."
        )
    state: dict[str, Any] = {
        "stage": "planning",
        "plan": [],
        "next_index": 0,
        "workflow": {
            "id": workflow.id,
            "name": workflow.name,
            "supervisor_id": supervisor.id,
            "supervisor_name": supervisor.name,
            "member_ids": [agent.id for agent in members],
            "max_subtasks": workflow.max_subtasks,
        },
        "supervisor_metrics": {},
        "tracked_run_ids": [],
    }
    timestamp = now_iso()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO workflow_runs (
                workflow_id, workflow_name, supervisor_id, supervisor_name, task,
                status, stage, final_output, error, state, pending_run_id, pending_step_index,
                llm_calls, tool_calls, input_tokens, output_tokens, cost_usd, duration_ms,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'running', 'planning', '', NULL, ?, NULL, NULL,
                      0, 0, 0, 0, 0, 0, ?, ?)
            """,
            (
                workflow.id,
                workflow.name,
                supervisor.id,
                supervisor.name,
                task,
                json.dumps(state, ensure_ascii=False),
                timestamp,
                timestamp,
            ),
        )
        run_id = int(cursor.lastrowid)
    return await _advance(run_id)


async def run_chat_orchestration(
    supervisor_id: str,
    member_ids: list[str],
    task: str,
    *,
    attachment_ids: list[str] | None = None,
) -> WorkflowRunOut:
    """يشغّل مهمة تنسيق مباشرة من المحادثة: الوكيل النشط منسّق والوكلاء المختارون فريق تنفيذ."""
    supervisor = get_agent(supervisor_id)
    if supervisor is None:
        raise WorkflowConfigError(
            "الوكيل النشط المحدد لم يعد موجوداً. اختر وكيلاً متاحاً ثم أعد المحاولة."
        )
    cleaned_ids: list[str] = []
    for raw_id in member_ids:
        agent_id = (raw_id or "").strip()
        if agent_id and agent_id not in cleaned_ids:
            cleaned_ids.append(agent_id)
    if supervisor.id in cleaned_ids:
        raise WorkflowConfigError(
            "لا يمكن اختيار الوكيل النشط ضمن الفريق؛ فهو يعمل تلقائياً كمنسّق للمهمة."
        )
    missing = [agent_id for agent_id in cleaned_ids if get_agent(agent_id) is None]
    if missing:
        raise WorkflowConfigError(
            "بعض الوكلاء المختارين لم يعودوا موجودين. حدّث اختيار الفريق ثم أعد المحاولة."
        )
    members = [
        agent
        for agent_id in cleaned_ids
        if (agent := get_agent(agent_id)) is not None
    ]
    if not members:
        raise WorkflowConfigError(
            "اختر وكيلاً واحداً على الأقل ليعمل مع الوكيل النشط في مهمة التنسيق."
        )
    cleaned_attachments = []
    for raw_id in attachment_ids or []:
        attachment_id = (raw_id or "").strip()
        if attachment_id and attachment_id not in cleaned_attachments:
            cleaned_attachments.append(attachment_id)
    if cleaned_attachments:
        # التحقق مبكراً من وجود المرفقات قبل بدء التخطيط أو تنفيذ أي مهمة فرعية.
        prepare_message_with_attachments(task, cleaned_attachments)

    state: dict[str, Any] = {
        "stage": "planning",
        "plan": [],
        "next_index": 0,
        "origin": "chat",
        "attachment_ids": cleaned_attachments,
        "workflow": {
            "id": CHAT_ORCHESTRATION_WORKFLOW_ID,
            "name": CHAT_ORCHESTRATION_NAME,
            "supervisor_id": supervisor.id,
            "supervisor_name": supervisor.name,
            "member_ids": [agent.id for agent in members],
            "max_subtasks": CHAT_ORCHESTRATION_MAX_SUBTASKS,
        },
        "supervisor_metrics": {},
        "tracked_run_ids": [],
    }
    timestamp = now_iso()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO workflow_runs (
                workflow_id, workflow_name, origin, supervisor_id, supervisor_name, task,
                status, stage, final_output, error, state, pending_run_id, pending_step_index,
                llm_calls, tool_calls, input_tokens, output_tokens, cost_usd, duration_ms,
                created_at, updated_at
            ) VALUES (?, ?, 'chat', ?, ?, ?, 'running', 'planning', '', NULL, ?, NULL, NULL,
                      0, 0, 0, 0, 0, 0, ?, ?)
            """,
            (
                CHAT_ORCHESTRATION_WORKFLOW_ID,
                CHAT_ORCHESTRATION_NAME,
                supervisor.id,
                supervisor.name,
                task,
                json.dumps(state, ensure_ascii=False),
                timestamp,
                timestamp,
            ),
        )
        run_id = int(cursor.lastrowid)
    return await _advance(run_id)


async def resume_workflow_run(run_id: int) -> WorkflowRunOut:
    raw = _load_raw_run(run_id)
    if raw is None:
        raise WorkflowRunNotFoundError()
    if raw.get("status") == "completed":
        return _to_out(raw)
    return await _advance(run_id)


async def decide_workflow_approval(run_id: int, payload: RunApprovalIn) -> WorkflowRunOut:
    raw = _load_raw_run(run_id)
    if raw is None:
        raise WorkflowRunNotFoundError()
    if raw.get("status") != "awaiting_approval" or not raw.get("pending_run_id"):
        raise WorkflowStateError("هذا التدفق لا ينتظر موافقة بشرية حالياً.")
    pending_run_id = int(raw["pending_run_id"])
    try:
        await decide_run_approval(pending_run_id, payload)
    except RunNotFoundError as exc:
        raise WorkflowStateError(
            "تعذّر العثور على تنفيذ الوكيل المرتبط بطلب الموافقة. يمكنك تحديث الحالة أو استئناف التدفق."
        ) from exc
    except RunApprovalError as exc:
        member_run = get_run(pending_run_id)
        if member_run is not None and member_run.status in {"completed", "failed"}:
            # تم اتخاذ القرار من صفحة أخرى (مثل سجل التنفيذ)؛ نكمل من نقطة الحفظ.
            return await _advance(run_id)
        raise WorkflowStateError(exc.message) from exc
    return await _advance(run_id)
