"""خدمة مجموعات التقييم واختبارات الانحدار للوكلاء والتدفقات."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from ..db import get_db
from ..repositories import get_agent, now_iso
from ..schemas import (
    EvaluationCaseIn,
    EvaluationCaseOut,
    EvaluationCaseResultOut,
    EvaluationRegressionOut,
    EvaluationRunOut,
    EvaluationSetCreate,
    EvaluationSetOut,
    EvaluationSetUpdate,
)
from ..services import AgentNotFoundError, execute_and_record
from ..workflows import (
    WorkflowConfigError,
    WorkflowNotFoundError,
    get_workflow,
    run_workflow,
)
from ..workflows.text import clip_text
from .scoring import score_case


class EvaluationNotFoundError(Exception):
    def __init__(self, message: str = "مجموعة التقييم المطلوبة غير موجودة.") -> None:
        super().__init__(message)
        self.message = message


class EvaluationRunNotFoundError(Exception):
    def __init__(self, message: str = "عملية التقييم المطلوبة غير موجودة.") -> None:
        super().__init__(message)
        self.message = message


class EvaluationValidationError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ------------------------------- قراءة الصفوف -------------------------------


def _get_set_row(set_id: str) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM evaluation_sets WHERE id = ?", (set_id,)).fetchone()
    return dict(row) if row else None


def _get_run_row(run_id: int | None) -> dict[str, Any] | None:
    if run_id is None:
        return None
    with get_db() as conn:
        row = conn.execute("SELECT * FROM evaluation_runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


_SET_SELECT = """
SELECT es.*,
       (SELECT COUNT(*) FROM evaluation_runs er WHERE er.set_id = es.id) AS runs_count,
       (SELECT er.id FROM evaluation_runs er WHERE er.set_id = es.id
        ORDER BY er.id DESC LIMIT 1) AS latest_run_id
FROM evaluation_sets es
"""


def _target_name(target_type: str, target_id: str) -> str:
    if target_type == "workflow":
        workflow = get_workflow(target_id)
        return workflow.name if workflow else "تدفق محذوف"
    agent = get_agent(target_id)
    return agent.name if agent else "وكيل محذوف"


def _validate_target(target_type: str, target_id: str) -> str:
    if target_type == "workflow":
        workflow = get_workflow(target_id)
        if workflow is None:
            raise EvaluationValidationError(
                "التدفق المستهدف لمجموعة التقييم غير موجود. اختر تدفقاً متاحاً."
            )
        return workflow.name
    agent = get_agent(target_id)
    if agent is None:
        raise EvaluationValidationError(
            "الوكيل المستهدف لمجموعة التقييم غير موجود. اختر وكيلاً متاحاً."
        )
    return agent.name


def _parse_json_list(raw: str | None) -> list[Any]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _normalize_cases(cases: list[EvaluationCaseIn]) -> list[EvaluationCaseOut]:
    result: list[EvaluationCaseOut] = []
    used_ids: set[str] = set()
    for index, case in enumerate(cases):
        task = str(case.task or "").strip()
        if not task:
            raise EvaluationValidationError("نص حالة الاختبار مطلوب.")
        raw_id = str(case.id or "").strip()[:40]
        if raw_id and raw_id not in used_ids:
            case_id = raw_id
        else:
            number = index + 1
            while f"case_{number}" in used_ids:
                number += 1
            case_id = f"case_{number}"
        used_ids.add(case_id)
        result.append(
            EvaluationCaseOut(
                id=case_id,
                task=task,
                expected_keywords=list(case.expected_keywords),
            )
        )
    if not result:
        raise EvaluationValidationError("أضف حالة اختبار واحدة على الأقل لمجموعة التقييم.")
    return result


def _cases_from_row(row: dict[str, Any]) -> list[EvaluationCaseOut]:
    cases: list[EvaluationCaseOut] = []
    for index, item in enumerate(_parse_json_list(row.get("cases"))):
        if not isinstance(item, dict):
            continue
        cases.append(
            EvaluationCaseOut(
                id=str(item.get("id") or f"case_{index + 1}"),
                task=str(item.get("task") or ""),
                expected_keywords=[
                    str(keyword)
                    for keyword in (item.get("expected_keywords") or [])
                    if str(keyword).strip()
                ],
            )
        )
    return cases


def _case_to_dict(case: EvaluationCaseOut) -> dict[str, Any]:
    return {
        "id": case.id,
        "task": case.task,
        "expected_keywords": list(case.expected_keywords),
    }


def _set_out(row: dict[str, Any]) -> EvaluationSetOut:
    baseline_run_id = row.get("baseline_run_id")
    baseline_row = _get_run_row(int(baseline_run_id)) if baseline_run_id else None
    latest_run_id = row.get("latest_run_id")
    latest_row = _get_run_row(int(latest_run_id)) if latest_run_id else None
    latest_regressions = 0
    latest_improvements = 0
    if latest_row is not None:
        latest_out = _run_row_to_out(latest_row, baseline_row)
        if latest_out.regression.has_baseline:
            latest_regressions = latest_out.regression.regressions
            latest_improvements = latest_out.regression.improvements
    return EvaluationSetOut(
        id=str(row["id"]),
        name=str(row["name"]),
        description=str(row["description"] or ""),
        target_type=str(row["target_type"]),  # type: ignore[arg-type]
        target_id=str(row["target_id"]),
        target_name=_target_name(str(row["target_type"]), str(row["target_id"])),
        cases=_cases_from_row(row),
        baseline_run_id=int(baseline_run_id) if baseline_run_id else None,
        runs_count=int(row.get("runs_count") or 0),
        latest_run_id=int(latest_run_id) if latest_run_id else None,
        latest_pass_rate=float(latest_row["pass_rate"]) if latest_row else None,
        latest_avg_score=float(latest_row["avg_score"]) if latest_row else None,
        baseline_pass_rate=float(baseline_row["pass_rate"]) if baseline_row else None,
        latest_regressions=latest_regressions,
        latest_improvements=latest_improvements,
        last_run_at=str(latest_row["created_at"]) if latest_row else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _case_regression(
    current: dict[str, Any],
    baseline: dict[str, Any] | None,
) -> str:
    if baseline is None:
        return "new"
    current_passed = bool(current.get("passed"))
    baseline_passed = bool(baseline.get("passed"))
    current_score = float(current.get("score") or 0.0)
    baseline_score = float(baseline.get("score") or 0.0)
    if current_passed and not baseline_passed:
        return "improvement"
    if not current_passed and baseline_passed:
        return "regression"
    if abs(current_score - baseline_score) <= 0.05:
        return "unchanged"
    return "improvement" if current_score > baseline_score else "regression"


def _run_row_to_out(
    row: dict[str, Any],
    baseline_row: dict[str, Any] | None,
) -> EvaluationRunOut:
    raw_results = [item for item in _parse_json_list(row.get("results")) if isinstance(item, dict)]
    run_id = int(row["id"])
    is_baseline = baseline_row is not None and int(baseline_row["id"]) == run_id
    markers: list[str]
    baseline_map: dict[str, dict[str, Any]] = {}
    if is_baseline:
        markers = ["baseline"] * len(raw_results)
    elif baseline_row is not None:
        baseline_map = {
            str(item.get("case_id")): item
            for item in _parse_json_list(baseline_row.get("results"))
            if isinstance(item, dict)
        }
        markers = [
            _case_regression(item, baseline_map.get(str(item.get("case_id"))))
            for item in raw_results
        ]
    else:
        markers = ["new"] * len(raw_results)

    results: list[EvaluationCaseResultOut] = []
    for item, marker in zip(raw_results, markers):
        payload = {
            "case_id": str(item.get("case_id") or ""),
            "task": str(item.get("task") or ""),
            "expected_keywords": list(item.get("expected_keywords") or []),
            "passed": bool(item.get("passed")),
            "score": float(item.get("score") or 0.0),
            "matched_keywords": list(item.get("matched_keywords") or []),
            "missing_keywords": list(item.get("missing_keywords") or []),
            "status": str(item.get("status") or "failed"),
            "error": item.get("error"),
            "output_excerpt": str(item.get("output_excerpt") or ""),
            "workflow_run_id": item.get("workflow_run_id"),
            "agent_run_id": item.get("agent_run_id"),
            "duration_ms": int(item.get("duration_ms") or 0),
            "input_tokens": int(item.get("input_tokens") or 0),
            "output_tokens": int(item.get("output_tokens") or 0),
            "cost_usd": float(item.get("cost_usd") or 0.0),
            "regression": marker,
        }
        results.append(EvaluationCaseResultOut(**payload))

    regressions = sum(1 for marker in markers if marker == "regression")
    improvements = sum(1 for marker in markers if marker == "improvement")
    unchanged = sum(1 for marker in markers if marker in {"unchanged", "baseline"})
    new_cases = sum(1 for marker in markers if marker == "new")
    has_baseline = baseline_row is not None and not is_baseline
    regression = EvaluationRegressionOut(
        has_baseline=has_baseline,
        baseline_run_id=int(baseline_row["id"]) if baseline_row is not None else None,
        baseline_pass_rate=(
            float(baseline_row["pass_rate"]) if baseline_row is not None else None
        ),
        pass_rate_delta=(
            round(float(row["pass_rate"]) - float(baseline_row["pass_rate"]), 1)
            if has_baseline and baseline_row is not None
            else 0.0
        ),
        avg_score_delta=(
            round(float(row["avg_score"]) - float(baseline_row["avg_score"]), 1)
            if has_baseline and baseline_row is not None
            else 0.0
        ),
        regressions=regressions,
        improvements=improvements,
        unchanged=unchanged,
        new_cases=new_cases,
        has_regressions=regressions > 0,
    )
    return EvaluationRunOut(
        id=run_id,
        set_id=str(row["set_id"]),
        set_name=str(row["set_name"]),
        target_type=str(row["target_type"]),  # type: ignore[arg-type]
        target_id=str(row["target_id"]),
        target_name=str(row["target_name"]),
        results=results,
        passed_count=int(row.get("passed_count") or 0),
        total_count=int(row.get("total_count") or 0),
        pass_rate=float(row.get("pass_rate") or 0.0),
        avg_score=float(row.get("avg_score") or 0.0),
        total_tokens=int(row.get("total_tokens") or 0),
        cost_usd=float(row.get("cost_usd") or 0.0),
        duration_ms=int(row.get("duration_ms") or 0),
        is_baseline=is_baseline,
        regression=regression,
        created_at=str(row["created_at"]),
    )


# ------------------------------- CRUD -------------------------------


def list_evaluation_sets() -> list[EvaluationSetOut]:
    with get_db() as conn:
        rows = conn.execute(_SET_SELECT + " ORDER BY es.created_at ASC").fetchall()
    return [_set_out(dict(row)) for row in rows]


def get_evaluation_set(set_id: str) -> EvaluationSetOut | None:
    with get_db() as conn:
        row = conn.execute(_SET_SELECT + " WHERE es.id = ?", (set_id,)).fetchone()
    return _set_out(dict(row)) if row else None


def create_evaluation_set(payload: EvaluationSetCreate) -> EvaluationSetOut:
    name = payload.name.strip()
    if len(name) < 2:
        raise EvaluationValidationError("اسم مجموعة التقييم قصير جداً.")
    _validate_target(payload.target_type, payload.target_id)
    cases = _normalize_cases(payload.cases)
    set_id = f"evs_{uuid.uuid4().hex[:10]}"
    timestamp = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO evaluation_sets (
                id, name, description, target_type, target_id, cases, baseline_run_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                set_id,
                name,
                payload.description.strip(),
                payload.target_type,
                payload.target_id,
                json.dumps([_case_to_dict(case) for case in cases], ensure_ascii=False),
                timestamp,
                timestamp,
            ),
        )
    created = get_evaluation_set(set_id)
    assert created is not None
    return created


def update_evaluation_set(set_id: str, payload: EvaluationSetUpdate) -> EvaluationSetOut | None:
    existing = _get_set_row(set_id)
    if existing is None:
        return None
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    name = str(data.get("name", existing["name"])).strip()
    if len(name) < 2:
        raise EvaluationValidationError("اسم مجموعة التقييم قصير جداً.")
    description = str(data.get("description", existing["description"] or "")).strip()
    target_type = str(data.get("target_type", existing["target_type"]))
    target_id = str(data.get("target_id", existing["target_id"])).strip()
    _validate_target(target_type, target_id)
    old_cases = _cases_from_row(existing)
    if "cases" in data:
        cases = _normalize_cases(payload.cases or [])
    else:
        cases = old_cases
    target_changed = (
        target_type != str(existing["target_type"]) or target_id != str(existing["target_id"])
    )
    cases_changed = [ _case_to_dict(case) for case in cases ] != [
        _case_to_dict(case) for case in old_cases
    ]
    baseline_run_id = existing.get("baseline_run_id")
    if target_changed or cases_changed:
        baseline_run_id = None
    with get_db() as conn:
        conn.execute(
            """
            UPDATE evaluation_sets SET
                name = ?, description = ?, target_type = ?, target_id = ?,
                cases = ?, baseline_run_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                name,
                description,
                target_type,
                target_id,
                json.dumps([_case_to_dict(case) for case in cases], ensure_ascii=False),
                baseline_run_id,
                now_iso(),
                set_id,
            ),
        )
    return get_evaluation_set(set_id)


def delete_evaluation_set(set_id: str) -> bool:
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM evaluation_sets WHERE id = ?", (set_id,))
        if cursor.rowcount == 0:
            return False
        conn.execute("DELETE FROM evaluation_runs WHERE set_id = ?", (set_id,))
        return True


# ------------------------------- تشغيل التقييم -------------------------------


def _extract_failure_note(status: str, error: str | None) -> str | None:
    if status == "awaiting_approval":
        return (
            "توقف التنفيذ بانتظار موافقة بشرية؛ أكمل الموافقة من صفحة التدفقات أو سجل التنفيذ "
            "ثم أعد تشغيل التقييم."
        )
    if status == "failed":
        return error or "فشل تنفيذ الهدف دون رسالة خطأ."
    return None


async def run_evaluation(set_id: str) -> EvaluationRunOut:
    set_row = _get_set_row(set_id)
    if set_row is None:
        raise EvaluationNotFoundError()
    target_type = str(set_row["target_type"])
    target_id = str(set_row["target_id"])
    target_name = _validate_target(target_type, target_id)
    cases = _cases_from_row(set_row)
    if not cases:
        raise EvaluationValidationError("مجموعة التقييم لا تحتوي على حالات اختبار.")

    started = time.perf_counter()
    results: list[dict[str, Any]] = []
    total_tokens = 0
    total_cost = 0.0
    for case in cases:
        keywords = list(case.expected_keywords)
        workflow_run_id: int | None = None
        agent_run_id: int | None = None
        if target_type == "workflow":
            try:
                workflow_run = await run_workflow(target_id, case.task)
            except (WorkflowNotFoundError, WorkflowConfigError) as exc:
                raise EvaluationValidationError(exc.message) from exc
            status = workflow_run.status
            output = workflow_run.final_output if status == "completed" else ""
            error = _extract_failure_note(status, workflow_run.error)
            workflow_run_id = workflow_run.id
            duration_ms = workflow_run.duration_ms
            input_tokens = workflow_run.input_tokens
            output_tokens = workflow_run.output_tokens
            cost_usd = workflow_run.cost_usd
        else:
            agent = get_agent(target_id)
            if agent is None:
                raise EvaluationValidationError(
                    "الوكيل المستهدف لمجموعة التقييم لم يعد موجوداً."
                )
            try:
                agent_run = await execute_and_record(target_id, case.task)
            except AgentNotFoundError as exc:
                raise EvaluationValidationError(exc.message) from exc
            status = agent_run.status
            output = agent_run.final_output if status == "completed" else ""
            error = _extract_failure_note(status, agent_run.error)
            agent_run_id = agent_run.id
            duration_ms = agent_run.duration_ms
            input_tokens = agent_run.input_tokens
            output_tokens = agent_run.output_tokens
            cost_usd = agent_run.cost_usd

        scored = score_case(output, status, keywords)
        total_tokens += int(input_tokens or 0) + int(output_tokens or 0)
        total_cost += float(cost_usd or 0.0)
        results.append(
            {
                "case_id": case.id,
                "task": case.task,
                "expected_keywords": keywords,
                "passed": scored["passed"],
                "score": scored["score"],
                "matched_keywords": scored["matched_keywords"],
                "missing_keywords": scored["missing_keywords"],
                "status": status,
                "error": error,
                "output_excerpt": clip_text(output.strip(), 1600),
                "workflow_run_id": workflow_run_id,
                "agent_run_id": agent_run_id,
                "duration_ms": int(duration_ms or 0),
                "input_tokens": int(input_tokens or 0),
                "output_tokens": int(output_tokens or 0),
                "cost_usd": round(float(cost_usd or 0.0), 8),
            }
        )

    total_count = len(results)
    passed_count = sum(1 for item in results if item["passed"])
    pass_rate = round((passed_count / total_count) * 100, 1) if total_count else 0.0
    avg_score = (
        round(sum(float(item["score"]) for item in results) / total_count, 1)
        if total_count
        else 0.0
    )
    duration_ms = max(
        int((time.perf_counter() - started) * 1000),
        sum(int(item["duration_ms"] or 0) for item in results),
    )
    timestamp = now_iso()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO evaluation_runs (
                set_id, set_name, target_type, target_id, target_name, cases_snapshot,
                results, passed_count, total_count, pass_rate, avg_score, total_tokens,
                cost_usd, duration_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                set_id,
                str(set_row["name"]),
                target_type,
                target_id,
                target_name,
                json.dumps([_case_to_dict(case) for case in cases], ensure_ascii=False),
                json.dumps(results, ensure_ascii=False),
                passed_count,
                total_count,
                pass_rate,
                avg_score,
                total_tokens,
                round(total_cost, 8),
                duration_ms,
                timestamp,
            ),
        )
        run_id = int(cursor.lastrowid)
        if not set_row.get("baseline_run_id"):
            conn.execute(
                "UPDATE evaluation_sets SET baseline_run_id = ?, updated_at = ? WHERE id = ?",
                (run_id, timestamp, set_id),
            )
    run_row = _get_run_row(run_id)
    assert run_row is not None
    updated_set = _get_set_row(set_id)
    baseline_row = _get_run_row(
        int(updated_set["baseline_run_id"]) if updated_set and updated_set.get("baseline_run_id") else None
    )
    return _run_row_to_out(run_row, baseline_row)


def list_evaluation_runs(set_id: str, limit: int = 20) -> list[EvaluationRunOut]:
    set_row = _get_set_row(set_id)
    if set_row is None:
        raise EvaluationNotFoundError()
    baseline_id = set_row.get("baseline_run_id")
    baseline_row = _get_run_row(int(baseline_id)) if baseline_id else None
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM evaluation_runs WHERE set_id = ? ORDER BY id DESC LIMIT ?",
            (set_id, limit),
        ).fetchall()
    return [_run_row_to_out(dict(row), baseline_row) for row in rows]


def set_evaluation_baseline(set_id: str, run_id: int) -> EvaluationSetOut:
    set_row = _get_set_row(set_id)
    if set_row is None:
        raise EvaluationNotFoundError()
    run_row = _get_run_row(run_id)
    if run_row is None or str(run_row["set_id"]) != set_id:
        raise EvaluationRunNotFoundError("عملية التقييم المطلوبة لا تنتمي إلى هذه المجموعة.")
    with get_db() as conn:
        conn.execute(
            "UPDATE evaluation_sets SET baseline_run_id = ?, updated_at = ? WHERE id = ?",
            (run_id, now_iso(), set_id),
        )
    updated = get_evaluation_set(set_id)
    assert updated is not None
    return updated
