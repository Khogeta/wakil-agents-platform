"""سجل التنفيذ الموحّد: تنفيذات الوكلاء العادية ومهام التنسيق متعدد الوكلاء من المحادثة."""
from __future__ import annotations

import json
from typing import Any

from .db import get_db
from .schemas import HistoryItemOut, HistoryListOut


def _parse_state(raw_state: Any) -> dict[str, Any]:
    try:
        state = json.loads(raw_state or "{}")
    except (TypeError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _orchestration_counts(state: dict[str, Any]) -> tuple[int, int, int]:
    workflow = state.get("workflow") if isinstance(state.get("workflow"), dict) else {}
    raw_members = workflow.get("member_ids") if isinstance(workflow, dict) else []
    member_ids = {
        str(item)
        for item in (raw_members if isinstance(raw_members, list) else [])
        if isinstance(item, str) and item
    }
    raw_plan = state.get("plan") if isinstance(state.get("plan"), list) else []
    plan = [item for item in raw_plan if isinstance(item, dict)]
    if not member_ids:
        member_ids = {
            str(item.get("agent_id"))
            for item in plan
            if item.get("agent_id")
        }
    completed = sum(1 for item in plan if str(item.get("status") or "") == "completed")
    return len(member_ids), len(plan), completed


def _build_filters(
    *,
    status: str | None,
    agent_id: str | None,
    search: str | None,
) -> tuple[str, str, list[Any], list[Any]]:
    run_where = ["workflow_run_id IS NULL"]
    wf_where = ["origin = 'chat'"]
    run_params: list[Any] = []
    wf_params: list[Any] = []
    if agent_id:
        run_where.append("agent_id = ?")
        run_params.append(agent_id)
        wf_where.append("supervisor_id = ?")
        wf_params.append(agent_id)
    if status:
        run_where.append("status = ?")
        run_params.append(status)
        wf_where.append("status = ?")
        wf_params.append(status)
    query = (search or "").strip().lower()
    if query:
        pattern = f"%{query}%"
        run_where.append(
            "(LOWER(task) LIKE ? OR LOWER(agent_name) LIKE ? OR CAST(id AS TEXT) LIKE ?)"
        )
        run_params.extend([pattern, pattern, pattern])
        wf_where.append(
            "(LOWER(task) LIKE ? OR LOWER(supervisor_name) LIKE ? OR CAST(id AS TEXT) LIKE ?)"
        )
        wf_params.extend([pattern, pattern, pattern])
    return " AND ".join(run_where), " AND ".join(wf_where), run_params, wf_params


def list_history(
    *,
    status: str | None = None,
    agent_id: str | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> HistoryListOut:
    run_clause, wf_clause, run_params, wf_params = _build_filters(
        status=status,
        agent_id=agent_id,
        search=search,
    )
    union_sql = f"""
        SELECT 'run' AS kind, id, task, status, agent_id, agent_name, created_at,
               tool_calls, input_tokens, output_tokens, duration_ms, provider, model,
               0 AS member_count, 0 AS total_steps, 0 AS completed_steps,
               '' AS state
        FROM runs
        WHERE {run_clause}
        UNION ALL
        SELECT 'orchestration' AS kind, id, task, status, supervisor_id AS agent_id,
               supervisor_name AS agent_name, created_at,
               tool_calls, input_tokens, output_tokens, duration_ms,
               '' AS provider, '' AS model,
               0 AS member_count, 0 AS total_steps, 0 AS completed_steps,
               state
        FROM workflow_runs
        WHERE {wf_clause}
    """
    params = [*run_params, *wf_params]
    with get_db() as conn:
        total = int(
            conn.execute(f"SELECT COUNT(*) AS c FROM ({union_sql})", params).fetchone()["c"]
        )
        rows = conn.execute(
            f"SELECT * FROM ({union_sql}) ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    items: list[HistoryItemOut] = []
    for row in rows:
        member_count = 0
        total_steps = 0
        completed_steps = 0
        if row["kind"] == "orchestration":
            state = _parse_state(row["state"])
            member_count, total_steps, completed_steps = _orchestration_counts(state)
        items.append(
            HistoryItemOut(
                kind=row["kind"],
                id=int(row["id"]),
                task=str(row["task"] or ""),
                status=str(row["status"] or ""),
                agent_id=str(row["agent_id"] or ""),
                agent_name=str(row["agent_name"] or ""),
                created_at=str(row["created_at"] or ""),
                tool_calls=int(row["tool_calls"] or 0),
                input_tokens=int(row["input_tokens"] or 0),
                output_tokens=int(row["output_tokens"] or 0),
                duration_ms=int(row["duration_ms"] or 0),
                provider=str(row["provider"] or ""),
                model=str(row["model"] or ""),
                member_count=member_count,
                total_steps=total_steps,
                completed_steps=completed_steps,
            )
        )
    return HistoryListOut(items=items, total=total, limit=limit, offset=offset)


__all__ = ["list_history"]
