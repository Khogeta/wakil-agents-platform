"""مستودع البيانات: كل عمليات القراءة والكتابة الخاصة بالوكلاء والتنفيذات."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import get_db
from .schemas import AgentCreate, AgentOut, AgentUpdate, PendingApprovalOut, RunOut, StatsOut


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _agent_from_row(row: sqlite3.Row) -> AgentOut:
    return AgentOut(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        instructions=row["instructions"],
        provider=row["provider"],
        model=row["model"],
        tools=json.loads(row["tools"]),
        skills=json.loads(row["skills"]) if "skills" in row.keys() and row["skills"] else [],
        max_steps=row["max_steps"],
        unlimited_steps=(
            bool(row["unlimited_steps"]) if "unlimited_steps" in row.keys() else False
        ),
        max_output_tokens=row["max_output_tokens"] if "max_output_tokens" in row.keys() else 0,
        memory_enabled=bool(row["memory_enabled"]),
        memory_window=row["memory_window"],
        unlimited_memory=(
            bool(row["unlimited_memory"]) if "unlimited_memory" in row.keys() else False
        ),
        color=row["color"],
        icon=row["icon"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        runs_count=row["runs_count"] if "runs_count" in row.keys() else 0,
    )


def _run_from_row(row: sqlite3.Row) -> RunOut:
    steps = json.loads(row["steps"])
    output_truncated = any(
        isinstance(step, dict)
        and isinstance(step.get("meta"), dict)
        and bool(step["meta"].get("truncated"))
        for step in steps
    )
    pending_approval: PendingApprovalOut | None = None
    raw_pending = row["pending_approval"] if "pending_approval" in row.keys() else None
    if raw_pending:
        try:
            parsed_pending = json.loads(raw_pending)
        except (TypeError, ValueError):
            parsed_pending = None
        if isinstance(parsed_pending, dict):
            pending_approval = PendingApprovalOut(**parsed_pending)
    feedback: dict[str, Any] | None = None
    if "feedback_rating" in row.keys() and row["feedback_rating"] in (1, -1):
        feedback = {
            "rating": int(row["feedback_rating"]),
            "note": row["feedback_note"] or "",
            "updated_at": row["feedback_at"] or "",
        }
    return RunOut(
        id=row["id"],
        agent_id=row["agent_id"],
        agent_name=row["agent_name"],
        task=row["task"],
        status=row["status"],
        final_output=row["final_output"],
        error=row["error"],
        steps=steps,
        llm_calls=row["llm_calls"],
        tool_calls=row["tool_calls"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cost_usd=row["cost_usd"],
        duration_ms=row["duration_ms"],
        provider=row["provider"],
        model=row["model"],
        output_truncated=output_truncated,
        pending_approval=pending_approval,
        feedback=feedback,
        workflow_run_id=row["workflow_run_id"] if "workflow_run_id" in row.keys() else None,
        workflow_step_index=(
            row["workflow_step_index"] if "workflow_step_index" in row.keys() else None
        ),
        created_at=row["created_at"],
    )


# ------------------------------- الوكلاء -------------------------------

_AGENT_SELECT = """
SELECT a.*, (SELECT COUNT(*) FROM runs r WHERE r.agent_id = a.id) AS runs_count
FROM agents a
"""


def list_agents() -> list[AgentOut]:
    with get_db() as conn:
        rows = conn.execute(_AGENT_SELECT + " ORDER BY a.created_at ASC").fetchall()
    return [_agent_from_row(row) for row in rows]


def get_agent(agent_id: str) -> AgentOut | None:
    with get_db() as conn:
        row = conn.execute(_AGENT_SELECT + " WHERE a.id = ?", (agent_id,)).fetchone()
    return _agent_from_row(row) if row else None


def create_agent(payload: AgentCreate, *, agent_id: str | None = None) -> AgentOut:
    agent_id = agent_id or f"agt_{uuid.uuid4().hex[:10]}"
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO agents (
                id, name, description, instructions, provider, model, tools, skills,
                max_steps, unlimited_steps, max_output_tokens, memory_enabled, memory_window,
                unlimited_memory, color, icon, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                payload.name,
                payload.description,
                payload.instructions,
                payload.provider,
                payload.model,
                json.dumps(payload.tools, ensure_ascii=False),
                json.dumps(payload.skills, ensure_ascii=False),
                payload.max_steps,
                int(payload.unlimited_steps),
                payload.max_output_tokens,
                int(payload.memory_enabled),
                payload.memory_window,
                int(payload.unlimited_memory),
                payload.color,
                payload.icon,
                timestamp,
                timestamp,
            ),
        )
    agent = get_agent(agent_id)
    assert agent is not None
    return agent


def update_agent(agent_id: str, payload: AgentUpdate) -> AgentOut | None:
    existing = get_agent(agent_id)
    if existing is None:
        return None
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    current = existing.model_dump()
    merged = {**current, **data, "updated_at": now_iso()}
    with get_db() as conn:
        conn.execute(
            """
            UPDATE agents SET
                name = ?, description = ?, instructions = ?, provider = ?, model = ?,
                tools = ?, skills = ?, max_steps = ?, unlimited_steps = ?,
                max_output_tokens = ?, memory_enabled = ?, memory_window = ?,
                unlimited_memory = ?, color = ?, icon = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                merged["name"],
                merged["description"],
                merged["instructions"],
                merged["provider"],
                merged["model"],
                json.dumps(merged["tools"], ensure_ascii=False),
                json.dumps(merged.get("skills") or [], ensure_ascii=False),
                merged["max_steps"],
                int(bool(merged.get("unlimited_steps"))),
                merged["max_output_tokens"],
                int(merged["memory_enabled"]),
                merged["memory_window"],
                int(bool(merged.get("unlimited_memory"))),
                merged["color"],
                merged["icon"],
                merged["updated_at"],
                agent_id,
            ),
        )
    return get_agent(agent_id)


def delete_agent(agent_id: str) -> bool:
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
        return cursor.rowcount > 0


# ------------------------------- التنفيذات -------------------------------

_RUN_SELECT = """
SELECT id, agent_id, agent_name, task, status, final_output, error, steps,
       llm_calls, tool_calls, input_tokens, output_tokens, cost_usd, duration_ms,
       provider, model, internal_state, pending_approval,
       feedback_rating, feedback_note, feedback_at,
       workflow_run_id, workflow_step_index, created_at
FROM runs
"""


def _encode_optional_json(value: dict[str, Any] | None) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, default=str)


def create_run(
    *,
    agent: AgentOut,
    task: str,
    status: str,
    final_output: str,
    error: str | None,
    steps: list[dict[str, Any]],
    llm_calls: int,
    tool_calls: int,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    duration_ms: int,
    pending_approval: dict[str, Any] | None = None,
    internal_state: dict[str, Any] | None = None,
    workflow_run_id: int | None = None,
    workflow_step_index: int | None = None,
    created_at: str | None = None,
) -> RunOut:
    snapshot = agent.model_dump(
        include={
            "id", "name", "description", "instructions", "provider", "model",
            "tools", "skills", "max_steps", "unlimited_steps", "max_output_tokens",
            "memory_enabled", "memory_window", "unlimited_memory",
        }
    )
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO runs (
                agent_id, agent_name, agent_snapshot, task, status, final_output, error,
                steps, llm_calls, tool_calls, input_tokens, output_tokens, cost_usd,
                duration_ms, provider, model, internal_state, pending_approval,
                workflow_run_id, workflow_step_index, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent.id,
                agent.name,
                json.dumps(snapshot, ensure_ascii=False),
                task,
                status,
                final_output,
                error,
                json.dumps(steps, ensure_ascii=False),
                llm_calls,
                tool_calls,
                input_tokens,
                output_tokens,
                round(cost_usd, 8),
                duration_ms,
                agent.provider,
                agent.model,
                _encode_optional_json(internal_state),
                _encode_optional_json(pending_approval),
                workflow_run_id,
                workflow_step_index,
                created_at or now_iso(),
            ),
        )
        run_id = int(cursor.lastrowid)
    run = get_run(run_id)
    assert run is not None
    return run


def get_run_state(run_id: int) -> tuple[RunOut, dict[str, Any] | None] | None:
    """يعيد التنفيذ مع حالته الداخلية المحفوظة لاستئنافه بعد الموافقة البشرية."""
    with get_db() as conn:
        row = conn.execute(_RUN_SELECT + " WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    raw_state = row["internal_state"]
    state: dict[str, Any] | None = None
    if raw_state:
        try:
            parsed = json.loads(raw_state)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            state = parsed
    return _run_from_row(row), state


def update_run_state(
    run_id: int,
    *,
    status: str,
    final_output: str,
    error: str | None,
    steps: list[dict[str, Any]],
    llm_calls: int,
    tool_calls: int,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    duration_ms: int,
    pending_approval: dict[str, Any] | None,
    internal_state: dict[str, Any] | None,
) -> RunOut | None:
    with get_db() as conn:
        cursor = conn.execute(
            """
            UPDATE runs SET
                status = ?, final_output = ?, error = ?, steps = ?,
                llm_calls = ?, tool_calls = ?, input_tokens = ?, output_tokens = ?,
                cost_usd = ?, duration_ms = ?, pending_approval = ?, internal_state = ?
            WHERE id = ?
            """,
            (
                status,
                final_output,
                error,
                json.dumps(steps, ensure_ascii=False),
                llm_calls,
                tool_calls,
                input_tokens,
                output_tokens,
                round(cost_usd, 8),
                duration_ms,
                _encode_optional_json(pending_approval),
                _encode_optional_json(internal_state),
                run_id,
            ),
        )
        if cursor.rowcount == 0:
            return None
    return get_run(run_id)


def list_runs(
    *,
    agent_id: str | None = None,
    status: str | None = None,
    limit: int = 30,
    offset: int = 0,
) -> tuple[list[RunOut], int]:
    where: list[str] = []
    params: list[Any] = []
    if agent_id:
        where.append("agent_id = ?")
        params.append(agent_id)
    if status:
        where.append("status = ?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with get_db() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS c FROM runs{clause}", params).fetchone()["c"]
        rows = conn.execute(
            _RUN_SELECT + clause + " ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return [_run_from_row(row) for row in rows], int(total)


def get_run(run_id: int) -> RunOut | None:
    with get_db() as conn:
        row = conn.execute(_RUN_SELECT + " WHERE id = ?", (run_id,)).fetchone()
    return _run_from_row(row) if row else None


def list_runs_since(since_iso: str | None = None) -> list[RunOut]:
    """يعيد التنفيذات منذ وقت محدد (ISO UTC) أو كلها، مرتّبة من الأقدم للأحدث."""
    with get_db() as conn:
        if since_iso:
            rows = conn.execute(
                _RUN_SELECT + " WHERE created_at >= ? ORDER BY id ASC", (since_iso,)
            ).fetchall()
        else:
            rows = conn.execute(_RUN_SELECT + " ORDER BY id ASC").fetchall()
    return [_run_from_row(row) for row in rows]


def set_run_feedback(run_id: int, rating: int, note: str) -> RunOut | None:
    """يحفظ تقييم المستخدم لجودة الإجابة أو يستبدله إن وُجد."""
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE runs SET feedback_rating = ?, feedback_note = ?, feedback_at = ? WHERE id = ?",
            (int(rating), note[:500], now_iso(), run_id),
        )
        if cursor.rowcount == 0:
            return None
    return get_run(run_id)


def clear_run_feedback(run_id: int) -> RunOut | None:
    """يمسح تقييم المستخدم عن تنفيذ قائم."""
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE runs SET feedback_rating = NULL, feedback_note = '', feedback_at = NULL WHERE id = ?",
            (run_id,),
        )
        if cursor.rowcount == 0:
            return None
    return get_run(run_id)


def get_recent_memory_runs(
    agent_id: str,
    window: int,
    *,
    unlimited: bool = False,
) -> list[RunOut]:
    """آخر المهام الناجحة للوكيل لاستخدامها كذاكرة قصيرة المدى.

    عند ``unlimited=True`` تُعاد جميع مهام الوكيل الناجحة دون حد من التطبيق؛
    الحد العملي يصبح نافذة سياق النموذج نفسه.
    """
    if not unlimited and window <= 0:
        return []
    with get_db() as conn:
        if unlimited:
            rows = conn.execute(
                _RUN_SELECT
                + " WHERE agent_id = ? AND status = 'completed' ORDER BY id ASC",
                (agent_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                _RUN_SELECT
                + " WHERE agent_id = ? AND status = 'completed' ORDER BY id DESC LIMIT ?",
                (agent_id, window),
            ).fetchall()
    return [_run_from_row(row) for row in (rows if unlimited else reversed(rows))]


def get_stats() -> StatsOut:
    with get_db() as conn:
        agents_count = conn.execute("SELECT COUNT(*) AS c FROM agents").fetchone()["c"]
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS runs_count,
                COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0) AS completed_count,
                COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count,
                COALESCE(AVG(duration_ms), 0) AS avg_duration_ms,
                COALESCE(SUM(llm_calls), 0) AS llm_calls,
                COALESCE(SUM(tool_calls), 0) AS tool_calls,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(cost_usd), 0) AS cost_usd
            FROM runs
            """
        ).fetchone()
    runs_count = int(row["runs_count"])
    completed = int(row["completed_count"])
    success_rate = round((completed / runs_count) * 100, 1) if runs_count else 0.0
    input_tokens = int(row["input_tokens"])
    output_tokens = int(row["output_tokens"])
    return StatsOut(
        agents_count=int(agents_count),
        runs_count=runs_count,
        completed_count=completed,
        failed_count=int(row["failed_count"]),
        success_rate=success_rate,
        avg_duration_ms=int(round(row["avg_duration_ms"] or 0)),
        llm_calls=int(row["llm_calls"]),
        tool_calls=int(row["tool_calls"]),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        estimated_cost_usd=round(float(row["cost_usd"] or 0.0), 8),
    )
