"""اختبارات المرحلة السادسة: التدفقات متعددة الوكلاء، نقاط الحفظ، ومجموعات التقييم والانحدار."""
from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient


def agent_by_name(client: TestClient, name: str) -> dict[str, Any]:
    agents = client.get("/api/agents").json()
    return next(agent for agent in agents if agent["name"] == name)


def make_agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل اختبار التدفقات",
        "description": "وكيل اختبار عربي للمهام الفرعية.",
        "instructions": "أنت وكيل اختبار عربي دقيق يجيب بالعربية ويعتمد على أدواته المصرّح بها.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": ["calculator"],
        "skills": [],
        "max_steps": 4,
        "max_output_tokens": 0,
        "memory_enabled": False,
        "memory_window": 0,
        "color": "sky",
        "icon": "calculator",
    }
    payload.update(overrides)
    return payload


# ------------------------------ البذر والتعريفات ------------------------------


def test_phase6_seeds_workflow_and_evaluation_set(client):
    workflows = client.get("/api/workflows").json()
    assert len(workflows) >= 1
    seeded = next(item for item in workflows if item["name"] == "فريق التحليل والتقرير")
    assert seeded["supervisor_name"] == "مُعدّ التقارير"
    assert {member["name"] for member in seeded["members"]} == {
        "محلّل الأبحاث",
        "محلّل البيانات",
    }
    assert seeded["supervisor"]["id"] == seeded["supervisor_id"]
    assert seeded["max_subtasks"] == 4
    assert seeded["runs_count"] == 0
    assert seeded["created_at"]

    sets = client.get("/api/evaluation-sets").json()
    assert len(sets) >= 1
    eval_set = next(item for item in sets if item["name"] == "فحص دقة الإجابات الأساسية")
    assert eval_set["target_type"] == "workflow"
    assert eval_set["target_id"] == seeded["id"]
    assert eval_set["target_name"] == "فريق التحليل والتقرير"
    assert len(eval_set["cases"]) == 3
    assert eval_set["baseline_run_id"] is None
    assert eval_set["runs_count"] == 0
    assert {case["id"] for case in eval_set["cases"]} == {"case_1", "case_2", "case_3"}


def test_workflow_crud_and_validation(client):
    reports = agent_by_name(client, "مُعدّ التقارير")
    research = agent_by_name(client, "محلّل الأبحاث")
    analyst = agent_by_name(client, "محلّل البيانات")

    invalid_same = client.post(
        "/api/workflows",
        json={
            "name": "تدفق غير صالح",
            "supervisor_id": reports["id"],
            "member_ids": [reports["id"]],
        },
    )
    assert invalid_same.status_code == 422
    assert "المشرف" in invalid_same.json()["detail"]

    missing_agent = client.post(
        "/api/workflows",
        json={
            "name": "تدفق بوكيل محذوف",
            "supervisor_id": reports["id"],
            "member_ids": ["agt_missing"],
        },
    )
    assert missing_agent.status_code == 422
    assert "غير موجود" in missing_agent.json()["detail"]

    created_response = client.post(
        "/api/workflows",
        json={
            "name": "فريق اختبار",
            "description": "تدفق للاختبار",
            "supervisor_id": reports["id"],
            "member_ids": [research["id"], analyst["id"], research["id"]],
            "max_subtasks": 3,
        },
    )
    assert created_response.status_code == 201, created_response.text
    created = created_response.json()
    assert created["name"] == "فريق اختبار"
    assert created["member_ids"] == [research["id"], analyst["id"]]
    assert created["max_subtasks"] == 3
    workflow_id = created["id"]

    fetched = client.get(f"/api/workflows/{workflow_id}")
    assert fetched.status_code == 200
    assert fetched.json()["supervisor_id"] == reports["id"]

    patched = client.patch(
        f"/api/workflows/{workflow_id}",
        json={"name": "فريق اختبار معدّل", "max_subtasks": 5},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "فريق اختبار معدّل"
    assert patched.json()["max_subtasks"] == 5

    conflict = client.patch(
        f"/api/workflows/{workflow_id}",
        json={"member_ids": [reports["id"]]},
    )
    assert conflict.status_code == 422

    deleted = client.delete(f"/api/workflows/{workflow_id}")
    assert deleted.status_code == 200
    assert "تم حذف التدفق" in deleted.json()["message"]
    assert client.get(f"/api/workflows/{workflow_id}").status_code == 404
    assert client.delete(f"/api/workflows/{workflow_id}").status_code == 404


# ------------------------------ تشغيل التدفق والتوزيع ------------------------------


def test_workflow_distributes_tasks_among_members_and_synthesizes(client):
    seeded = next(
        item
        for item in client.get("/api/workflows").json()
        if item["name"] == "فريق التحليل والتقرير"
    )
    task = (
        "أعد تقريراً يجمع بين سياسة الإجازات السنوية وأداء المبيعات الشهرية "
        "مع أبرز المخاطر والتوصيات."
    )
    response = client.post(f"/api/workflows/{seeded['id']}/runs", json={"task": task})
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["workflow_id"] == seeded["id"]
    assert run["workflow_name"] == "فريق التحليل والتقرير"
    assert run["supervisor_name"] == "مُعدّ التقارير"
    assert run["total_steps"] == 2
    assert run["completed_steps"] == 2
    assert run["current_step_index"] == 2
    assert run["pending_approval"] is None
    assert run["resumable"] is False
    assert run["error"] is None
    assert {step["agent_name"] for step in run["plan"]} == {
        "محلّل الأبحاث",
        "محلّل البيانات",
    }
    assert all(step["status"] == "completed" for step in run["plan"])
    assert all(step["run_id"] for step in run["plan"])
    assert all(len(step["output"]) > 50 for step in run["plan"])
    assert all(step["rationale"] for step in run["plan"])
    assert "الخلاصة المنسّقة" in run["final_output"]
    assert "محلّل الأبحاث" in run["final_output"]
    assert "محلّل البيانات" in run["final_output"]
    assert "1,499" in run["final_output"] or "الإيرادات" in run["final_output"]
    assert run["llm_calls"] >= 4
    assert run["input_tokens"] > 0
    assert run["output_tokens"] > 0
    assert run["duration_ms"] >= 0

    for step in run["plan"]:
        member_run = client.get(f"/api/runs/{step['run_id']}").json()
        assert member_run["status"] == "completed"
        assert member_run["workflow_run_id"] == run["id"]
        assert member_run["workflow_step_index"] == step["index"]
        assert member_run["agent_id"] == step["agent_id"]

    listed = client.get("/api/workflow-runs", params={"workflow_id": seeded["id"]}).json()
    assert listed[0]["id"] == run["id"]
    assert listed[0]["final_output"] == run["final_output"]

    refreshed = next(
        item
        for item in client.get("/api/workflows").json()
        if item["id"] == seeded["id"]
    )
    assert refreshed["runs_count"] == 1
    assert refreshed["last_run_status"] == "completed"

    detail = client.get(f"/api/workflow-runs/{run['id']}")
    assert detail.status_code == 200
    assert detail.json()["plan"][0]["subtask"]
    assert client.get("/api/workflow-runs/999999").status_code == 404


# ------------------------------ نقاط الحفظ والاستئناف ------------------------------


def test_workflow_checkpoint_resumes_failed_subtask_without_rerun(client):
    reports = agent_by_name(client, "مُعدّ التقارير")
    research = agent_by_name(client, "محلّل الأبحاث")
    failing = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="محلّل بيانات بلا مفتاح",
            description="محلّل بيانات يستعلم من قاعدة البيانات.",
            provider="openai",
            model="gpt-4.1-mini",
            tools=["database_lookup"],
            icon="bar-chart",
            color="amber",
        ),
    ).json()
    workflow = client.post(
        "/api/workflows",
        json={
            "name": "تدفق اختبار الاستئناف",
            "supervisor_id": reports["id"],
            "member_ids": [research["id"], failing["id"]],
            "max_subtasks": 3,
        },
    ).json()

    task = "لخّص سياسة الإجازات السنوية وحلّل أداء المبيعات الشهرية."
    response = client.post(f"/api/workflows/{workflow['id']}/runs", json={"task": task})
    assert response.status_code == 201, response.text
    failed_run = response.json()
    assert failed_run["status"] == "failed"
    assert failed_run["error"]
    assert "المهمة الفرعية" in failed_run["error"]
    assert failed_run["completed_steps"] == 1
    assert failed_run["resumable"] is True
    assert failed_run["plan"][0]["status"] == "completed"
    assert failed_run["plan"][1]["status"] == "failed"
    first_run_id = failed_run["plan"][0]["run_id"]
    failed_member_run_id = failed_run["plan"][1]["run_id"]
    assert first_run_id and failed_member_run_id

    fixed = client.patch(
        f"/api/agents/{failing['id']}",
        json={"provider": "demo", "model": "demo-agent", "tools": ["database_lookup"]},
    )
    assert fixed.status_code == 200

    resumed_response = client.post(f"/api/workflow-runs/{failed_run['id']}/resume")
    assert resumed_response.status_code == 200, resumed_response.text
    resumed = resumed_response.json()
    assert resumed["status"] == "completed", resumed.get("error")
    assert resumed["completed_steps"] == 2
    assert resumed["error"] is None
    assert resumed["plan"][0]["run_id"] == first_run_id
    assert resumed["plan"][1]["run_id"] != failed_member_run_id
    assert all(step["status"] == "completed" for step in resumed["plan"])
    assert "الخلاصة المنسّقة" in resumed["final_output"]
    assert "الإيرادات" in resumed["final_output"]

    resumed_member_run = client.get(f"/api/runs/{resumed['plan'][1]['run_id']}").json()
    assert resumed_member_run["status"] == "completed"
    assert resumed_member_run["workflow_run_id"] == failed_run["id"]

    completed_again = client.post(f"/api/workflow-runs/{failed_run['id']}/resume").json()
    assert completed_again["status"] == "completed"
    assert completed_again["plan"][1]["run_id"] == resumed["plan"][1]["run_id"]


def test_workflow_approval_pauses_checkpoint_and_resumes(
    tmp_path,
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
):
    files_dir = tmp_path / "flows"
    files_dir.mkdir()
    monkeypatch.setenv("WAKIL_DATA_FILES_DIR", str(files_dir))
    from backend.app.config import get_settings

    get_settings.cache_clear()
    from backend.app.main import create_app

    with TestClient(create_app()) as client:
        reports = agent_by_name(client, "مُعدّ التقارير")
        file_agent = client.post(
            "/api/agents",
            json=make_agent_payload(
                name="وكيل إنشاء الملفات",
                description="ينشئ ملفات نصية في مجلد المعرفة.",
                instructions="أنت وكيل ينشئ الملفات النصية المطلوبة بدقة بعد موافقة المستخدم.",
                tools=["file_create"],
                icon="file-text",
                color="violet",
            ),
        ).json()
        workflow = client.post(
            "/api/workflows",
            json={
                "name": "تدفق بموافقة",
                "supervisor_id": reports["id"],
                "member_ids": [file_agent["id"]],
                "max_subtasks": 1,
            },
        ).json()

        response = client.post(
            f"/api/workflows/{workflow['id']}/runs",
            json={"task": "أنشئ ملف notes.md يحتوي على: مرحباً"},
        )
        assert response.status_code == 201, response.text
        paused = response.json()
        assert paused["status"] == "awaiting_approval", paused.get("error")
        assert paused["resumable"] is True
        assert paused["completed_steps"] == 0
        assert paused["plan"][0]["status"] == "awaiting_approval"
        assert paused["pending_run_id"] == paused["plan"][0]["run_id"]
        assert paused["pending_approval"]["tool_name"] == "file_create"
        assert paused["pending_approval"]["arguments"]["path"] == "notes.md"

        member_run = client.get(f"/api/runs/{paused['pending_run_id']}").json()
        assert member_run["status"] == "awaiting_approval"
        assert member_run["workflow_run_id"] == paused["id"]

        approved_response = client.post(
            f"/api/workflow-runs/{paused['id']}/approval",
            json={"decision": "approve", "note": "موافق على الإنشاء"},
        )
        assert approved_response.status_code == 200, approved_response.text
        approved = approved_response.json()
        assert approved["status"] == "completed", approved.get("error")
        assert approved["completed_steps"] == 1
        assert approved["pending_approval"] is None
        assert approved["plan"][0]["status"] == "completed"
        assert approved["plan"][0]["run_id"] == member_run["id"]
        assert "الخلاصة المنسّقة" in approved["final_output"]
        assert (files_dir / "notes.md").is_file()
        assert "مرحباً" in (files_dir / "notes.md").read_text(encoding="utf-8")

        final_member_run = client.get(f"/api/runs/{member_run['id']}").json()
        assert final_member_run["status"] == "completed"
        assert final_member_run["feedback"] is None

        repeated = client.post(
            f"/api/workflow-runs/{paused['id']}/approval",
            json={"decision": "approve"},
        )
        assert repeated.status_code == 409
        assert "لا ينتظر موافقة" in repeated.json()["detail"]


# ------------------------------ مجموعات التقييم والانحدار ------------------------------


def test_evaluation_baseline_regression_and_rebaseline(client):
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل حسابات التقييم",
            description="وكيل حسابات لتقييم الانحدار.",
            tools=["calculator"],
        ),
    ).json()
    created_response = client.post(
        "/api/evaluation-sets",
        json={
            "name": "فحص الحسابات",
            "description": "حالة خصم بسيطة",
            "target_type": "agent",
            "target_id": agent["id"],
            "cases": [
                {
                    "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟",
                    "expected_keywords": ["360", "2400"],
                }
            ],
        },
    )
    assert created_response.status_code == 201, created_response.text
    eval_set = created_response.json()
    set_id = eval_set["id"]
    assert eval_set["target_name"] == "وكيل حسابات التقييم"
    assert eval_set["cases"][0]["id"] == "case_1"
    assert eval_set["cases"][0]["expected_keywords"] == ["360", "2400"]
    assert eval_set["baseline_run_id"] is None

    baseline_response = client.post(f"/api/evaluation-sets/{set_id}/runs")
    assert baseline_response.status_code == 201, baseline_response.text
    baseline = baseline_response.json()
    assert baseline["pass_rate"] == 100.0
    assert baseline["passed_count"] == 1
    assert baseline["total_count"] == 1
    assert baseline["avg_score"] == 100.0
    assert baseline["is_baseline"] is True
    assert baseline["regression"]["has_baseline"] is False
    assert baseline["results"][0]["regression"] == "baseline"
    assert baseline["results"][0]["agent_run_id"]
    assert baseline["total_tokens"] > 0
    baseline_run_id = baseline["id"]

    updated_set = client.get(f"/api/evaluation-sets/{set_id}").json()
    assert updated_set["baseline_run_id"] == baseline_run_id
    assert updated_set["runs_count"] == 1
    assert updated_set["latest_run_id"] == baseline_run_id
    assert updated_set["latest_pass_rate"] == 100.0
    assert updated_set["baseline_pass_rate"] == 100.0
    assert updated_set["latest_regressions"] == 0

    # تعطيل الآلة الحاسبة يجعل الإجابة لا تحتوي الناتج 360 => انحدار واضح.
    assert (
        client.patch(f"/api/agents/{agent['id']}", json={"tools": []}).status_code == 200
    )
    regressed_response = client.post(f"/api/evaluation-sets/{set_id}/runs")
    assert regressed_response.status_code == 201, regressed_response.text
    regressed = regressed_response.json()
    assert regressed["pass_rate"] == 0.0
    assert regressed["passed_count"] == 0
    assert regressed["is_baseline"] is False
    assert regressed["regression"]["has_baseline"] is True
    assert regressed["regression"]["baseline_run_id"] == baseline_run_id
    assert regressed["regression"]["regressions"] == 1
    assert regressed["regression"]["has_regressions"] is True
    assert regressed["regression"]["pass_rate_delta"] == -100.0
    assert regressed["regression"]["avg_score_delta"] == -100.0
    assert regressed["regression"]["baseline_pass_rate"] == 100.0
    assert regressed["results"][0]["regression"] == "regression"
    assert regressed["results"][0]["missing_keywords"] == ["360", "2400"]
    assert regressed["results"][0]["score"] == 0.0

    listed = client.get(f"/api/evaluation-sets/{set_id}/runs").json()
    assert [item["id"] for item in listed] == [regressed["id"], baseline_run_id]
    assert listed[0]["results"][0]["regression"] == "regression"
    assert listed[1]["is_baseline"] is True
    assert listed[1]["results"][0]["regression"] == "baseline"

    refreshed = client.get(f"/api/evaluation-sets/{set_id}").json()
    assert refreshed["latest_regressions"] == 1
    assert refreshed["latest_pass_rate"] == 0.0
    assert refreshed["baseline_pass_rate"] == 100.0

    # تعيين التشغيل الثاني كخط أساس جديد يقلب المقارنة إلى تحسّن عند مقارنة الأول به.
    rebaselined = client.post(
        f"/api/evaluation-sets/{set_id}/runs/{regressed['id']}/baseline"
    )
    assert rebaselined.status_code == 200
    assert rebaselined.json()["baseline_run_id"] == regressed["id"]
    listed_after = client.get(f"/api/evaluation-sets/{set_id}/runs").json()
    assert listed_after[0]["is_baseline"] is True
    assert listed_after[1]["results"][0]["regression"] == "improvement"
    assert listed_after[1]["regression"]["improvements"] == 1

    # تعديل الحالات يصفّر خط الأساس لأن الحالات القديمة لم تعد قابلة للمقارنة.
    patched = client.patch(
        f"/api/evaluation-sets/{set_id}",
        json={
            "name": "فحص الحسابات المحدّث",
            "cases": [
                {
                    "id": "case_1",
                    "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟",
                    "expected_keywords": ["360"],
                },
                {
                    "task": "كم يساوي 10% من 500؟",
                    "expected_keywords": ["50"],
                },
            ],
        },
    )
    assert patched.status_code == 200, patched.text
    patched_set = patched.json()
    assert patched_set["baseline_run_id"] is None
    assert len(patched_set["cases"]) == 2
    assert patched_set["cases"][0]["id"] == "case_1"
    assert patched_set["cases"][1]["id"] == "case_2"

    name_only = client.patch(
        f"/api/evaluation-sets/{set_id}", json={"description": "وصف محدّث"}
    )
    assert name_only.status_code == 200
    assert name_only.json()["baseline_run_id"] is None


def test_evaluation_on_workflow_target_and_validation(client):
    eval_set = next(
        item
        for item in client.get("/api/evaluation-sets").json()
        if item["name"] == "فحص دقة الإجابات الأساسية"
    )
    response = client.post(f"/api/evaluation-sets/{eval_set['id']}/runs")
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["target_type"] == "workflow"
    assert run["target_name"] == "فريق التحليل والتقرير"
    assert run["passed_count"] == 3
    assert run["total_count"] == 3
    assert run["pass_rate"] == 100.0
    assert run["avg_score"] == 100.0
    assert run["is_baseline"] is True
    assert len(run["results"]) == 3
    for case in run["results"]:
        assert case["passed"] is True
        assert case["regression"] == "baseline"
        assert case["workflow_run_id"]
        assert case["agent_run_id"] is None
        assert case["output_excerpt"]
        workflow_run = client.get(f"/api/workflow-runs/{case['workflow_run_id']}").json()
        assert workflow_run["status"] == "completed"
        assert workflow_run["final_output"]

    assert client.post("/api/evaluation-sets", json={}).status_code == 422
    bad_target = client.post(
        "/api/evaluation-sets",
        json={
            "name": "مجموعة بهدف خاطئ",
            "target_type": "workflow",
            "target_id": "wf_missing",
            "cases": [{"task": "مهمة", "expected_keywords": ["كلمة"]}],
        },
    )
    assert bad_target.status_code == 422
    assert "غير موجود" in bad_target.json()["detail"]

    bad_agent_tools = client.post(
        "/api/evaluation-sets",
        json={
            "name": "مجموعة بوكيل خاطئ",
            "target_type": "agent",
            "target_id": "agt_missing",
            "cases": [{"task": "مهمة"}],
        },
    )
    assert bad_agent_tools.status_code == 422

    missing = client.post("/api/evaluation-sets/evs_missing/runs")
    assert missing.status_code == 404
    assert (
        client.post(f"/api/evaluation-sets/{eval_set['id']}/runs/999999/baseline").status_code
        == 404
    )
    assert client.get("/api/evaluation-sets/evs_missing/runs").status_code == 404
    assert client.patch("/api/evaluation-sets/evs_missing", json={"name": "جديد"}).status_code == 404
    assert client.delete("/api/evaluation-sets/evs_missing").status_code == 404

    # مجموعة وكيل بحالة تتطلب موافقة: تُسجَّل الحالة فاشلة مع سبب واضح ولا تعلق التقييم.
    reports = agent_by_name(client, "مُعدّ التقارير")
    file_agent = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل ملفات للتقييم", tools=["file_create"]),
    ).json()
    approval_set = client.post(
        "/api/evaluation-sets",
        json={
            "name": "فحص مسار الموافقة",
            "target_type": "agent",
            "target_id": file_agent["id"],
            "cases": [{"task": "أنشئ ملف eval_notes.md يحتوي على: نص", "expected_keywords": ["نص"]}],
        },
    ).json()
    approval_run = client.post(f"/api/evaluation-sets/{approval_set['id']}/runs").json()
    assert approval_run["passed_count"] == 0
    assert approval_run["results"][0]["status"] == "awaiting_approval"
    assert "موافقة" in approval_run["results"][0]["error"]
    assert approval_run["results"][0]["agent_run_id"]
    # حذف المجموعة يحذف تشغيلاتها أيضاً.
    assert client.delete(f"/api/evaluation-sets/{approval_set['id']}").status_code == 200
    assert client.get(f"/api/evaluation-sets/{approval_set['id']}").status_code == 404


# ------------------------------ مسار المشرف الحقيقي (بمحوّل وهمي) ------------------------------


@pytest.mark.asyncio
async def test_llm_planner_and_synthesis_with_fake_adapter(monkeypatch: pytest.MonkeyPatch):
    from backend.app.runtime.providers import LLMResponse
    from backend.app.schemas import AgentOut
    from backend.app.workflows import planner as planner_module
    from backend.app.workflows.planner import (
        WorkflowPlanningError,
        build_plan,
        synthesize,
    )

    supervisor = AgentOut(
        id="agt_sup",
        name="مشرف سحابي",
        description="مشرف",
        instructions="وزّع المهام ثم اجمع النتائج.",
        provider="openai",
        model="gpt-6.3-astra",
        tools=[],
        skills=[],
        max_steps=4,
        max_output_tokens=0,
        memory_enabled=False,
        memory_window=0,
        color="teal",
        icon="bot",
        created_at="2026-01-01T00:00:00.000Z",
        updated_at="2026-01-01T00:00:00.000Z",
    )
    worker_a = supervisor.model_copy(
        update={"id": "agt_a", "name": "محلل البيانات", "provider": "demo", "model": "demo-agent"}
    )
    worker_b = supervisor.model_copy(
        update={"id": "agt_b", "name": "محلل الأبحاث", "provider": "demo", "model": "demo-agent"}
    )
    calls: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []

    class FakeAdapter:
        def __init__(self, content: str) -> None:
            self.content = content

        async def complete(self, messages, tools):
            calls.append((messages, tools))
            return LLMResponse(
                content=self.content,
                input_tokens=120,
                output_tokens=30,
                cost_usd=0.0025,
                model_used="gpt-6.3-astra",
            )

    plan_content = """```json
    {"tasks": [
      {"agent_id": "agt_a", "title": "تحليل الأرقام", "subtask": "حلل المبيعات", "rationale": "متخصص"},
      {"agent_name": "محلل الأبحاث", "title": "مراجعة السياسة", "subtask": "راجع سياسة الإجازات"}
    ]}
    ```"""
    monkeypatch.setattr(planner_module, "get_adapter", lambda *a, **k: FakeAdapter(plan_content))
    outcome = await build_plan(supervisor, [worker_a, worker_b], "مهمة مركبة", 4)
    assert [task.agent_id for task in outcome.tasks] == ["agt_a", "agt_b"]
    assert outcome.tasks[0].title == "تحليل الأرقام"
    assert outcome.tasks[1].rationale == ""
    assert outcome.llm_calls == 1
    assert outcome.input_tokens == 120
    assert outcome.output_tokens == 30
    assert outcome.cost_usd == 0.0025
    assert calls[0][1] == []
    system_prompt = calls[0][0][0]["content"]
    assert "JSON" in system_prompt
    assert "agt_a" in calls[0][0][1]["content"]

    # خطة غير JSON أو بمعرّفات غير معروفة ترفض برسالة عربية واضحة.
    monkeypatch.setattr(
        planner_module, "get_adapter", lambda *a, **k: FakeAdapter("ليست خطة صالحة")
    )
    with pytest.raises(WorkflowPlanningError):
        await build_plan(supervisor, [worker_a], "مهمة", 4)

    unknown_agent = '{"tasks": [{"agent_id": "agt_unknown", "subtask": "مهمة"}]}'
    monkeypatch.setattr(planner_module, "get_adapter", lambda *a, **k: FakeAdapter(unknown_agent))
    with pytest.raises(WorkflowPlanningError):
        await build_plan(supervisor, [worker_a], "مهمة", 4)

    monkeypatch.setattr(
        planner_module, "get_adapter", lambda *a, **k: FakeAdapter("## الإجابة النهائية\nخلاصة موحدة")
    )
    synthesis = await synthesize(
        supervisor,
        "تدفق تجريبي",
        "المهمة الأصلية",
        [{"title": "تحليل", "agent_name": "محلل البيانات", "output": "نتيجة"}],
    )
    assert synthesis.content.startswith("## الإجابة النهائية")
    assert synthesis.llm_calls == 1
    assert synthesis.cost_usd == 0.0025

    empty = FakeAdapter("")
    monkeypatch.setattr(planner_module, "get_adapter", lambda *a, **k: empty)
    with pytest.raises(Exception) as exc_info:
        await synthesize(supervisor, "تدفق", "مهمة", [])
    assert "إجابة نهائية" in str(exc_info.value)


# ------------------------------ ترقية قاعدة البيانات القديمة ------------------------------


def test_init_db_upgrades_legacy_runs_and_creates_workflow_tables(isolated_env):
    from backend.app.config import get_settings
    from backend.app.db import init_db

    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        """
        CREATE TABLE runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            agent_name TEXT NOT NULL,
            agent_snapshot TEXT NOT NULL,
            task TEXT NOT NULL,
            status TEXT NOT NULL,
            final_output TEXT NOT NULL DEFAULT '',
            error TEXT,
            steps TEXT NOT NULL DEFAULT '[]',
            llm_calls INTEGER NOT NULL DEFAULT 0,
            tool_calls INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            provider TEXT NOT NULL DEFAULT 'demo',
            model TEXT NOT NULL DEFAULT 'demo-agent',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    init_db()

    with sqlite3.connect(settings.db_path) as check:
        run_columns = {row[1] for row in check.execute("PRAGMA table_info(runs)").fetchall()}
        tables = {
            row[0]
            for row in check.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        indexes = {
            row[0]
            for row in check.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
    assert {"workflow_run_id", "workflow_step_index"} <= run_columns
    assert {"workflows", "workflow_runs", "evaluation_sets", "evaluation_runs"} <= tables
    assert "idx_runs_workflow" in indexes
