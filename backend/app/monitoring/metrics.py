"""مقاييس المراقبة والتقييم: تجميع التنفيذات، لوحات المتابعة، واللقطات الدورية."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from ..db import get_db
from ..repositories import list_runs_since, now_iso
from ..schemas import (
    AgentMetricOut,
    DailyMetricOut,
    MetricsSnapshotOut,
    MonitoringOverviewOut,
    MonitoringQualityOut,
    MonitoringTotalsOut,
    ProviderMetricOut,
    RecentFailureOut,
    RecentFeedbackOut,
    RunOut,
    ToolUsageMetricOut,
)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _percent(part: int, whole: int) -> float:
    return round((part / whole) * 100, 1) if whole else 0.0


def _run_tokens(run: RunOut) -> int:
    return int(run.input_tokens or 0) + int(run.output_tokens or 0)


def _totals(runs: list[RunOut]) -> MonitoringTotalsOut:
    completed = sum(1 for run in runs if run.status == "completed")
    failed = sum(1 for run in runs if run.status == "failed")
    awaiting = sum(1 for run in runs if run.status == "awaiting_approval")
    input_tokens = sum(int(run.input_tokens or 0) for run in runs)
    output_tokens = sum(int(run.output_tokens or 0) for run in runs)
    duration_total = sum(int(run.duration_ms or 0) for run in runs)
    return MonitoringTotalsOut(
        runs_count=len(runs),
        completed_count=completed,
        failed_count=failed,
        awaiting_count=awaiting,
        success_rate=_percent(completed, len(runs)),
        avg_duration_ms=int(round(duration_total / len(runs))) if runs else 0,
        llm_calls=sum(int(run.llm_calls or 0) for run in runs),
        tool_calls=sum(int(run.tool_calls or 0) for run in runs),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        cost_usd=round(sum(float(run.cost_usd or 0.0) for run in runs), 8),
    )


def _quality(runs: list[RunOut]) -> tuple[MonitoringQualityOut, dict[str, dict[str, Any]]]:
    positive = 0
    negative = 0
    rated = 0
    truncated = 0
    tool_errors = 0
    counted_tool_steps = 0
    approvals_approved = 0
    approvals_rejected = 0
    pending_approvals = 0
    tools: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"calls": 0, "errors": 0, "duration_ms": 0}
    )
    for run in runs:
        if run.feedback is not None:
            rated += 1
            if run.feedback.rating == 1:
                positive += 1
            elif run.feedback.rating == -1:
                negative += 1
        if run.output_truncated:
            truncated += 1
        if run.status == "awaiting_approval":
            pending_approvals += 1
        for step in run.steps or []:
            if not isinstance(step, dict):
                continue
            step_type = step.get("type")
            if step_type == "tool":
                counted_tool_steps += 1
                tool_name = str(step.get("tool") or "unknown")
                duration = int(step.get("duration_ms") or 0)
                entry = tools[tool_name]
                entry["calls"] += 1
                entry["duration_ms"] += max(0, duration)
                if step.get("status") == "error":
                    tool_errors += 1
                    entry["errors"] += 1
            elif step_type == "approval":
                meta = step.get("meta") if isinstance(step.get("meta"), dict) else {}
                approval = meta.get("approval")
                if approval == "approved":
                    approvals_approved += 1
                elif approval == "rejected":
                    approvals_rejected += 1
    declared_tool_calls = sum(int(run.tool_calls or 0) for run in runs)
    tool_denominator = max(declared_tool_calls, counted_tool_steps)
    quality = MonitoringQualityOut(
        rated_count=rated,
        positive_count=positive,
        negative_count=negative,
        satisfaction_rate=_percent(positive, rated),
        truncated_count=truncated,
        truncated_rate=_percent(truncated, len(runs)),
        tool_errors=tool_errors,
        tool_error_rate=_percent(tool_errors, tool_denominator),
        approvals_approved=approvals_approved,
        approvals_rejected=approvals_rejected,
        pending_approvals=pending_approvals,
    )
    return quality, tools


def _daily(runs: list[RunOut], range_days: int, today: date) -> list[DailyMetricOut]:
    buckets: dict[str, dict[str, Any]] = {}
    start = today - timedelta(days=range_days - 1)
    for offset in range(range_days):
        day = (start + timedelta(days=offset)).isoformat()
        buckets[day] = {
            "runs": 0,
            "completed": 0,
            "failed": 0,
            "awaiting": 0,
            "tokens": 0,
            "cost_usd": 0.0,
            "duration_ms": 0,
        }
    for run in runs:
        parsed = _parse_iso(run.created_at)
        day_key = parsed.date().isoformat() if parsed else str(run.created_at or "")[:10]
        bucket = buckets.get(day_key)
        if bucket is None:
            continue
        bucket["runs"] += 1
        if run.status == "completed":
            bucket["completed"] += 1
        elif run.status == "failed":
            bucket["failed"] += 1
        elif run.status == "awaiting_approval":
            bucket["awaiting"] += 1
        bucket["tokens"] += _run_tokens(run)
        bucket["cost_usd"] += float(run.cost_usd or 0.0)
        bucket["duration_ms"] += int(run.duration_ms or 0)
    return [
        DailyMetricOut(
            date=day,
            runs=data["runs"],
            completed=data["completed"],
            failed=data["failed"],
            awaiting=data["awaiting"],
            tokens=data["tokens"],
            cost_usd=round(data["cost_usd"], 8),
            avg_duration_ms=int(round(data["duration_ms"] / data["runs"])) if data["runs"] else 0,
        )
        for day, data in buckets.items()
    ]


def _agent_metrics(runs: list[RunOut]) -> list[AgentMetricOut]:
    groups: dict[str, dict[str, Any]] = {}
    for run in runs:
        group = groups.setdefault(
            run.agent_id,
            {
                "agent_name": run.agent_name,
                "runs": 0,
                "completed": 0,
                "failed": 0,
                "duration_ms": 0,
                "tokens": 0,
                "cost_usd": 0.0,
                "tool_calls": 0,
                "rated": 0,
                "positive": 0,
                "negative": 0,
            },
        )
        group["agent_name"] = run.agent_name or group["agent_name"]
        group["runs"] += 1
        if run.status == "completed":
            group["completed"] += 1
        elif run.status == "failed":
            group["failed"] += 1
        group["duration_ms"] += int(run.duration_ms or 0)
        group["tokens"] += _run_tokens(run)
        group["cost_usd"] += float(run.cost_usd or 0.0)
        group["tool_calls"] += int(run.tool_calls or 0)
        if run.feedback is not None:
            group["rated"] += 1
            if run.feedback.rating == 1:
                group["positive"] += 1
            elif run.feedback.rating == -1:
                group["negative"] += 1
    metrics = [
        AgentMetricOut(
            agent_id=agent_id,
            agent_name=data["agent_name"],
            runs=data["runs"],
            completed=data["completed"],
            failed=data["failed"],
            success_rate=_percent(data["completed"], data["runs"]),
            avg_duration_ms=int(round(data["duration_ms"] / data["runs"])) if data["runs"] else 0,
            total_tokens=data["tokens"],
            cost_usd=round(data["cost_usd"], 8),
            tool_calls=data["tool_calls"],
            rated_count=data["rated"],
            positive_count=data["positive"],
            negative_count=data["negative"],
            satisfaction_rate=_percent(data["positive"], data["rated"]),
        )
        for agent_id, data in groups.items()
    ]
    metrics.sort(key=lambda item: (-item.runs, item.agent_name))
    return metrics


def _provider_metrics(runs: list[RunOut]) -> list[ProviderMetricOut]:
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        key = (run.provider, run.model)
        group = groups.setdefault(
            key,
            {
                "runs": 0,
                "completed": 0,
                "failed": 0,
                "tokens": 0,
                "cost_usd": 0.0,
                "duration_ms": 0,
            },
        )
        group["runs"] += 1
        if run.status == "completed":
            group["completed"] += 1
        elif run.status == "failed":
            group["failed"] += 1
        group["tokens"] += _run_tokens(run)
        group["cost_usd"] += float(run.cost_usd or 0.0)
        group["duration_ms"] += int(run.duration_ms or 0)
    metrics = [
        ProviderMetricOut(
            provider=provider,
            model=model,
            runs=data["runs"],
            completed=data["completed"],
            failed=data["failed"],
            success_rate=_percent(data["completed"], data["runs"]),
            total_tokens=data["tokens"],
            cost_usd=round(data["cost_usd"], 8),
            avg_duration_ms=int(round(data["duration_ms"] / data["runs"])) if data["runs"] else 0,
        )
        for (provider, model), data in groups.items()
    ]
    metrics.sort(key=lambda item: (-item.runs, item.provider, item.model))
    return metrics


def _tool_metrics(tool_map: dict[str, dict[str, Any]]) -> list[ToolUsageMetricOut]:
    metrics = [
        ToolUsageMetricOut(
            tool=tool,
            calls=data["calls"],
            errors=data["errors"],
            avg_duration_ms=int(round(data["duration_ms"] / data["calls"])) if data["calls"] else 0,
        )
        for tool, data in tool_map.items()
    ]
    metrics.sort(key=lambda item: (-item.calls, item.tool))
    return metrics


def _recent_feedback(runs: list[RunOut], limit: int = 5) -> list[RecentFeedbackOut]:
    rated_runs = [run for run in runs if run.feedback is not None]
    rated_runs.sort(
        key=lambda run: (
            _parse_iso(run.feedback.updated_at if run.feedback else None)
            or datetime.min.replace(tzinfo=timezone.utc),
            run.id,
        ),
        reverse=True,
    )
    return [
        RecentFeedbackOut(
            run_id=run.id,
            agent_name=run.agent_name,
            task=run.task,
            rating=run.feedback.rating if run.feedback else 1,
            note=run.feedback.note if run.feedback else "",
            updated_at=run.feedback.updated_at if run.feedback else "",
        )
        for run in rated_runs[:limit]
    ]


def _recent_failures(runs: list[RunOut], limit: int = 5) -> list[RecentFailureOut]:
    failed = [run for run in runs if run.status == "failed"]
    failed.sort(key=lambda run: run.id, reverse=True)
    return [
        RecentFailureOut(
            run_id=run.id,
            agent_name=run.agent_name,
            task=run.task,
            error=run.error or "",
            created_at=run.created_at,
        )
        for run in failed[:limit]
    ]


def _snapshot_from_row(row) -> MetricsSnapshotOut:
    return MetricsSnapshotOut(
        id=int(row["id"]),
        captured_at=row["captured_at"],
        window_hours=int(row["window_hours"]),
        source=row["source"],
        runs_count=int(row["runs_count"]),
        completed_count=int(row["completed_count"]),
        failed_count=int(row["failed_count"]),
        awaiting_count=int(row["awaiting_count"]),
        success_rate=float(row["success_rate"]),
        avg_duration_ms=int(row["avg_duration_ms"]),
        total_tokens=int(row["total_tokens"]),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        cost_usd=float(row["cost_usd"]),
        llm_calls=int(row["llm_calls"]),
        tool_calls=int(row["tool_calls"]),
        tool_errors=int(row["tool_errors"]),
        truncated_count=int(row["truncated_count"]),
        rated_count=int(row["rated_count"]),
        positive_count=int(row["positive_count"]),
        negative_count=int(row["negative_count"]),
        satisfaction_rate=float(row["satisfaction_rate"]),
    )


def list_snapshots(limit: int = 12) -> list[MetricsSnapshotOut]:
    limit = max(1, min(int(limit or 12), 200))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM metrics_snapshots ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_snapshot_from_row(row) for row in rows]


def collect_snapshot(window_hours: int = 24, source: str = "scheduled") -> MetricsSnapshotOut:
    """يحسب لقطة مقاييس للفترة الأخيرة ويحفظها في قاعدة البيانات."""
    window = max(1, min(int(window_hours or 24), 720))
    captured_at = now_iso()
    since_dt = datetime.now(timezone.utc) - timedelta(hours=window)
    runs = list_runs_since(_iso(since_dt))
    totals = _totals(runs)
    quality, _ = _quality(runs)
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO metrics_snapshots (
                captured_at, window_hours, runs_count, completed_count, failed_count,
                awaiting_count, success_rate, avg_duration_ms, total_tokens, input_tokens,
                output_tokens, cost_usd, llm_calls, tool_calls, tool_errors,
                truncated_count, rated_count, positive_count, negative_count,
                satisfaction_rate, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                captured_at,
                window,
                totals.runs_count,
                totals.completed_count,
                totals.failed_count,
                totals.awaiting_count,
                totals.success_rate,
                totals.avg_duration_ms,
                totals.total_tokens,
                totals.input_tokens,
                totals.output_tokens,
                totals.cost_usd,
                totals.llm_calls,
                totals.tool_calls,
                quality.tool_errors,
                quality.truncated_count,
                quality.rated_count,
                quality.positive_count,
                quality.negative_count,
                quality.satisfaction_rate,
                (source or "scheduled")[:40],
            ),
        )
        snapshot_id = int(cursor.lastrowid)
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM metrics_snapshots WHERE id = ?", (snapshot_id,)
        ).fetchone()
    assert row is not None
    return _snapshot_from_row(row)


def get_overview(days: int = 14, snapshots_limit: int = 12) -> MonitoringOverviewOut:
    range_days = max(1, min(int(days or 14), 90))
    now = datetime.now(timezone.utc)
    today = now.date()
    start_day = today - timedelta(days=range_days - 1)
    cutoff = _iso(datetime.combine(start_day, time.min, tzinfo=timezone.utc))
    runs = list_runs_since(cutoff)
    totals = _totals(runs)
    quality, tool_map = _quality(runs)
    return MonitoringOverviewOut(
        generated_at=_iso(now),
        range_days=range_days,
        totals=totals,
        quality=quality,
        daily=_daily(runs, range_days, today),
        agents=_agent_metrics(runs),
        providers=_provider_metrics(runs),
        tools=_tool_metrics(tool_map),
        recent_feedback=_recent_feedback(runs),
        recent_failures=_recent_failures(runs),
        snapshots=list_snapshots(snapshots_limit),
    )


__all__ = ["collect_snapshot", "get_overview", "list_snapshots"]
