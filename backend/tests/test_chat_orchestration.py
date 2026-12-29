"""اختبارات التنسيق متعدد الوكلاء المدمج في المحادثة وسجل التنفيذ الموحّد."""
from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient


def agent_by_name(client: TestClient, name: str) -> dict[str, Any]:
    agents = client.get("/api/agents").json()
    return next(agent for agent in agents if agent["name"] == name)


def test_chat_orchestration_runs_team_and_appears_in_history(client):
    initial_history = client.get("/api/history").json()
    assert initial_history["total"] == 4
    assert all(item["kind"] == "run" for item in initial_history["items"])

    reports = agent_by_name(client, "مُعدّ التقارير")
    research = agent_by_name(client, "محلّل الأبحاث")
    analyst = agent_by_name(client, "محلّل البيانات")
    task = (
        "أعد تقريراً يجمع بين سياسة الإجازات السنوية وأداء المبيعات الشهرية "
        "مع أبرز المخاطر والتوصيات."
    )
    response = client.post(
        "/api/orchestrations",
        json={
            "supervisor_id": reports["id"],
            "member_ids": [research["id"], analyst["id"], research["id"]],
            "task": task,
        },
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["origin"] == "chat"
    assert run["workflow_id"] == "chat-orchestration"
    assert run["supervisor_id"] == reports["id"]
    assert run["supervisor_name"] == "مُعدّ التقارير"
    assert run["status"] == "completed", run.get("error")
    assert run["total_steps"] == 2
    assert run["completed_steps"] == 2
    assert all(step["status"] == "completed" for step in run["plan"])
    assert all(step["run_id"] for step in run["plan"])
    assert "أداء المبيعات" in run["final_output"] or "المبيعات" in run["final_output"]

    for step in run["plan"]:
        member_run = client.get(f"/api/runs/{step['run_id']}").json()
        assert member_run["workflow_run_id"] == run["id"]
        assert member_run["agent_id"] == step["agent_id"]

    detail = client.get(f"/api/workflow-runs/{run['id']}").json()
    assert detail["origin"] == "chat"
    assert detail["plan"][0]["subtask"]

    history = client.get("/api/history").json()
    assert history["total"] == 5
    newest = history["items"][0]
    assert newest["kind"] == "orchestration"
    assert newest["id"] == run["id"]
    assert newest["task"] == task
    assert newest["agent_id"] == reports["id"]
    assert newest["agent_name"] == "مُعدّ التقارير"
    assert newest["status"] == "completed"
    assert newest["member_count"] == 2
    assert newest["total_steps"] == 2
    assert newest["completed_steps"] == 2
    assert newest["input_tokens"] == run["input_tokens"]
    assert newest["output_tokens"] == run["output_tokens"]
    assert sum(1 for item in history["items"] if item["kind"] == "run") == 4

    filtered = client.get(
        "/api/history", params={"agent_id": research["id"], "status": "completed"}
    ).json()
    # لا يظهر عضو الفريق كتنفيذ عادي منفصل؛ فلترته بالوكيل لا تعيد مهمة التنسيق (منسّقها مختلف).
    assert all(item["kind"] == "run" for item in filtered["items"])
    orchestrated = client.get(
        "/api/history", params={"agent_id": reports["id"], "status": "completed"}
    ).json()
    assert "orchestration" in [item["kind"] for item in orchestrated["items"]]
    assert all(item["agent_id"] == reports["id"] for item in orchestrated["items"])
    searched = client.get("/api/history", params={"search": "التوصيات"}).json()
    assert any(item["kind"] == "orchestration" and item["id"] == run["id"] for item in searched["items"])
    missing = client.get("/api/history", params={"search": "لا-يوجد-بهذا-النص"}).json()
    assert missing["total"] == 0


def test_chat_orchestration_validation(client):
    reports = agent_by_name(client, "مُعدّ التقارير")
    research = agent_by_name(client, "محلّل الأبحاث")

    same_supervisor = client.post(
        "/api/orchestrations",
        json={
            "supervisor_id": reports["id"],
            "member_ids": [reports["id"]],
            "task": "اكتب تقريراً قصيراً.",
        },
    )
    assert same_supervisor.status_code == 422
    assert "منسّق" in same_supervisor.json()["detail"]

    missing_agent = client.post(
        "/api/orchestrations",
        json={
            "supervisor_id": reports["id"],
            "member_ids": ["agt_missing"],
            "task": "اكتب تقريراً قصيراً.",
        },
    )
    assert missing_agent.status_code == 422
    assert "غير موجود" in missing_agent.json()["detail"] or "لم يعودوا موجودين" in missing_agent.json()["detail"]

    missing_supervisor = client.post(
        "/api/orchestrations",
        json={
            "supervisor_id": "agt_missing",
            "member_ids": [research["id"]],
            "task": "اكتب تقريراً قصيراً.",
        },
    )
    assert missing_supervisor.status_code == 422

    no_members = client.post(
        "/api/orchestrations",
        json={"supervisor_id": reports["id"], "member_ids": [], "task": "اكتب تقريراً قصيراً."},
    )
    assert no_members.status_code == 422

    empty_task = client.post(
        "/api/orchestrations",
        json={"supervisor_id": reports["id"], "member_ids": [research["id"]], "task": "   "},
    )
    assert empty_task.status_code == 422

    assert client.get("/api/history").json()["total"] == 4


def test_chat_orchestration_approval_pauses_and_history_indicates_it(
    tmp_path,
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
):
    files_dir = tmp_path / "chat-flows"
    files_dir.mkdir()
    monkeypatch.setenv("WAKIL_DATA_FILES_DIR", str(files_dir))
    from backend.app.config import get_settings

    get_settings.cache_clear()
    from backend.app.main import create_app

    with TestClient(create_app()) as client:
        reports = agent_by_name(client, "مُعدّ التقارير")
        file_agent = client.post(
            "/api/agents",
            json={
                "name": "وكيل ملفات المحادثة",
                "description": "ينشئ ملفات نصية بعد موافقة بشرية.",
                "instructions": "أنشئ الملف المطلوب بعد الموافقة.",
                "provider": "demo",
                "model": "demo-agent",
                "tools": ["file_create"],
                "skills": [],
                "max_steps": 4,
                "max_output_tokens": 0,
                "memory_enabled": False,
                "memory_window": 0,
                "color": "violet",
                "icon": "file-text",
            },
        ).json()
        response = client.post(
            "/api/orchestrations",
            json={
                "supervisor_id": reports["id"],
                "member_ids": [file_agent["id"]],
                "task": "أنشئ ملف notes.md يحتوي على: موافقة",
            },
        )
        assert response.status_code == 201, response.text
        paused = response.json()
        assert paused["origin"] == "chat"
        assert paused["status"] == "awaiting_approval", paused.get("error")
        assert paused["resumable"] is True
        assert paused["pending_approval"]["tool_name"] == "file_create"

        history = client.get("/api/history").json()
        item = next(
            entry
            for entry in history["items"]
            if entry["kind"] == "orchestration" and entry["id"] == paused["id"]
        )
        assert item["status"] == "awaiting_approval"
        assert item["member_count"] == 1

        approved = client.post(
            f"/api/workflow-runs/{paused['id']}/approval",
            json={"decision": "approve", "note": "موافقة على الإنشاء"},
        )
        assert approved.status_code == 200, approved.text
        completed = approved.json()
        assert completed["status"] == "completed", completed.get("error")
        assert completed["origin"] == "chat"
        assert (files_dir / "notes.md").is_file()

        history_after = client.get("/api/history", params={"status": "completed"}).json()
        entry = next(
            entry
            for entry in history_after["items"]
            if entry["kind"] == "orchestration" and entry["id"] == paused["id"]
        )
        assert entry["completed_steps"] == 1


def test_init_db_adds_origin_to_legacy_workflow_runs(isolated_env):
    from backend.app.config import get_settings

    db_path = get_settings().db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id TEXT NOT NULL,
            workflow_name TEXT NOT NULL,
            supervisor_id TEXT NOT NULL,
            supervisor_name TEXT NOT NULL,
            task TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running',
            stage TEXT NOT NULL DEFAULT 'planning',
            final_output TEXT NOT NULL DEFAULT '',
            error TEXT,
            state TEXT NOT NULL DEFAULT '{}',
            pending_run_id INTEGER,
            pending_step_index INTEGER,
            llm_calls INTEGER NOT NULL DEFAULT 0,
            tool_calls INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.close()

    from backend.app.db import init_db

    init_db()
    with sqlite3.connect(db_path) as check:
        columns = {row[1] for row in check.execute("PRAGMA table_info(workflow_runs)").fetchall()}
    assert "origin" in columns
