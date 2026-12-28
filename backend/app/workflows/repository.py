"""مستودع تعريفات التدفقات متعددة الوكلاء."""
from __future__ import annotations

import json
import sqlite3
import uuid

from ..db import get_db
from ..repositories import get_agent, now_iso
from ..schemas import (
    WorkflowCreate,
    WorkflowMemberOut,
    WorkflowOut,
    WorkflowUpdate,
)


def _member_out(agent_id: str) -> WorkflowMemberOut:
    agent = get_agent(agent_id)
    if agent is None:
        return WorkflowMemberOut(
            id=agent_id,
            name="وكيل محذوف",
            description="هذا الوكيل لم يعد موجوداً في مساحة العمل.",
            provider="",
            model="",
            icon="bot",
            color="rose",
        )
    return WorkflowMemberOut(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        provider=agent.provider,
        model=agent.model,
        icon=agent.icon,
        color=agent.color,
    )


_WORKFLOW_SELECT = """
SELECT w.*,
       (SELECT COUNT(*) FROM workflow_runs wr WHERE wr.workflow_id = w.id) AS runs_count,
       (SELECT wr.status FROM workflow_runs wr WHERE wr.workflow_id = w.id
        ORDER BY wr.id DESC LIMIT 1) AS last_run_status
FROM workflows w
"""


def _workflow_from_row(row: sqlite3.Row) -> WorkflowOut:
    member_ids = json.loads(row["member_ids"] or "[]")
    supervisor = _member_out(row["supervisor_id"])
    members = [_member_out(agent_id) for agent_id in member_ids]
    return WorkflowOut(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        supervisor_id=row["supervisor_id"],
        supervisor_name=supervisor.name,
        supervisor=supervisor,
        member_ids=member_ids,
        members=members,
        max_subtasks=row["max_subtasks"],
        runs_count=row["runs_count"] if "runs_count" in row.keys() else 0,
        last_run_status=(
            row["last_run_status"] if "last_run_status" in row.keys() else None
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_workflows() -> list[WorkflowOut]:
    with get_db() as conn:
        rows = conn.execute(_WORKFLOW_SELECT + " ORDER BY w.created_at ASC").fetchall()
    return [_workflow_from_row(row) for row in rows]


def get_workflow(workflow_id: str) -> WorkflowOut | None:
    with get_db() as conn:
        row = conn.execute(_WORKFLOW_SELECT + " WHERE w.id = ?", (workflow_id,)).fetchone()
    return _workflow_from_row(row) if row else None


def create_workflow(payload: WorkflowCreate, *, workflow_id: str | None = None) -> WorkflowOut:
    workflow_id = workflow_id or f"wf_{uuid.uuid4().hex[:10]}"
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO workflows (
                id, name, description, supervisor_id, member_ids, max_subtasks,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                workflow_id,
                payload.name,
                payload.description,
                payload.supervisor_id,
                json.dumps(payload.member_ids, ensure_ascii=False),
                payload.max_subtasks,
                timestamp,
                timestamp,
            ),
        )
    workflow = get_workflow(workflow_id)
    assert workflow is not None
    return workflow


def update_workflow(workflow_id: str, payload: WorkflowUpdate) -> WorkflowOut | None:
    existing = get_workflow(workflow_id)
    if existing is None:
        return None
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    merged = {
        "name": data.get("name", existing.name),
        "description": data.get("description", existing.description),
        "supervisor_id": data.get("supervisor_id", existing.supervisor_id),
        "member_ids": data.get("member_ids", existing.member_ids),
        "max_subtasks": data.get("max_subtasks", existing.max_subtasks),
    }
    with get_db() as conn:
        conn.execute(
            """
            UPDATE workflows SET
                name = ?, description = ?, supervisor_id = ?, member_ids = ?,
                max_subtasks = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                merged["name"],
                merged["description"],
                merged["supervisor_id"],
                json.dumps(merged["member_ids"], ensure_ascii=False),
                merged["max_subtasks"],
                now_iso(),
                workflow_id,
            ),
        )
    return get_workflow(workflow_id)


def delete_workflow(workflow_id: str) -> bool:
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        return cursor.rowcount > 0
