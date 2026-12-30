"""اختبارات الواجهة البرمجية: الكتالوج، إدارة الوكلاء، التنفيذ، وسجل الأثر."""
from __future__ import annotations

from typing import Any


def agent_by_name(client, name: str) -> dict[str, Any]:
    agents = client.get("/api/agents").json()
    return next(agent for agent in agents if agent["name"] == name)


def make_agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل الاختبار",
        "description": "وكيل مخصص لاختبارات المنصة.",
        "instructions": "أنت وكيل اختبار عربي دقيق. استخدم الأدوات المصرّح بها ولا تختلق المعلومات.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": ["calculator"],
        "max_steps": 6,
        "max_output_tokens": 0,
        "memory_enabled": True,
        "memory_window": 3,
        "color": "sky",
        "icon": "calculator",
    }
    payload.update(overrides)
    return payload


# ------------------------------ الكتالوج والصحة ------------------------------


def test_health_endpoint(client):
    from backend.app.version import APP_VERSION

    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "app": "وكيل",
        "version": APP_VERSION,
        "database": "sqlite",
        "demo_ready": True,
    }


def test_storage_endpoint_reports_active_files_directory(client):
    response = client.get("/api/storage")
    assert response.status_code == 200
    from backend.app.config import APP_HOME, get_settings

    settings = get_settings()
    expected = settings.data_files_dir.resolve()
    body = response.json()
    assert body["files_dir"] == str(expected)
    assert body["backups_dir"] == str((expected.parent / "file_backups").resolve())
    assert body["screenshots_dir"] == str(settings.screenshots_dir.resolve())
    assert body["documents_dir"] == str(settings.documents_dir.resolve())
    assert body["skills_dir"] == str(settings.skills_dir.resolve())
    assert body["db_path"] == str(settings.db_path.resolve())
    assert body["business_db_path"] == str(settings.business_db_path.resolve())
    assert body["app_data_dir"] == str(APP_HOME.resolve())
    assert body["is_desktop"] is False
    assert body["customized"] == []
    assert body["defaults"]["files_dir"] == str(expected)
    assert body["defaults"]["backups_dir"] == str((expected.parent / "file_backups").resolve())


def test_providers_catalog_exposes_demo_and_cloud_options(client):
    response = client.get("/api/providers")
    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}
    assert set(providers) == {"demo", "openai", "anthropic", "deepseek", "grok", "openrouter", "ollama"}

    demo = providers["demo"]
    assert demo["configured"] is True
    assert demo["is_demo"] is True
    assert demo["requires_key"] is False
    assert demo["models"] == ["demo-agent"]
    assert demo["title_ar"]

    openai = providers["openai"]
    assert openai["configured"] is False
    assert openai["requires_key"] is True
    assert openai["supports_custom_models"] is True
    assert openai["suggested_models"] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]
    assert "gpt-6.3-astra" in openai["models"]
    assert "OPENAI_API_KEY" in openai["key_hint_ar"]

    anthropic = providers["anthropic"]
    assert anthropic["configured"] is False
    assert anthropic["requires_key"] is True
    assert anthropic["supports_custom_models"] is True
    assert anthropic["base_url"] == "https://api.anthropic.com/v1"
    assert "claude-sonnet-5.5" in anthropic["models"]
    assert "ANTHROPIC_API_KEY" in anthropic["key_hint_ar"]

    ollama = providers["ollama"]
    assert ollama["configured"] is True
    assert ollama["requires_key"] is False

    grok = providers["grok"]
    assert grok["configured"] is False
    assert grok["requires_key"] is True
    assert grok["base_url"] == "https://api.grok.com/v1"
    assert "grok-4.7" in grok["models"]


def test_tools_endpoint_lists_registered_tools_with_arabic_metadata(client):
    response = client.get("/api/tools")
    assert response.status_code == 200
    tools = {item["name"]: item for item in response.json()}
    assert set(tools) == {
        "calculator",
        "database_lookup",
        "file_reader",
        "file_create",
        "file_edit",
        "document_search",
        "screen_capture",
        "web_browse",
    }
    for tool in tools.values():
        assert tool["title_ar"]
        assert tool["description_ar"]
        assert tool["permission_ar"]
        assert tool["example_ar"]
        assert tool["enabled"] is True
        assert "properties" in tool["parameters"]
    assert tools["database_lookup"]["parameters"]["properties"]["limit"]["default"] == 25
    assert tools["calculator"]["parameters"]["required"] == ["expression"]
    assert tools["file_create"]["requires_approval"] is True
    assert tools["file_edit"]["requires_approval"] is True
    assert tools["file_reader"]["requires_approval"] is False
    assert tools["document_search"]["requires_approval"] is False
    assert tools["screen_capture"]["requires_approval"] is False
    assert "الشاشة" in tools["screen_capture"]["title_ar"]
    assert tools["screen_capture"]["parameters"]["properties"]["monitor"]["default"] == "primary"
    assert tools["web_browse"]["requires_approval"] is False
    assert "متوسط" in tools["web_browse"]["risk_ar"]
    assert "action" in tools["web_browse"]["parameters"]["properties"]


def test_seeded_workspace_stats(client):
    stats = client.get("/api/stats").json()
    assert stats["agents_count"] == 3
    assert stats["runs_count"] == 4
    assert stats["completed_count"] == 4
    assert stats["failed_count"] == 0
    assert stats["success_rate"] == 100.0
    assert stats["llm_calls"] >= 8
    assert stats["tool_calls"] >= 5
    assert stats["input_tokens"] > 0
    assert stats["output_tokens"] > 0
    assert stats["total_tokens"] == stats["input_tokens"] + stats["output_tokens"]
    assert stats["estimated_cost_usd"] == 0.0
    assert stats["avg_duration_ms"] >= 0


# ------------------------------ إدارة الوكلاء ------------------------------


def test_list_agents_returns_three_seeded_agents_with_counts(client):
    response = client.get("/api/agents")
    assert response.status_code == 200
    agents = response.json()
    assert len(agents) == 3
    assert {agent["name"] for agent in agents} == {"محلّل الأبحاث", "محلّل البيانات", "مُعدّ التقارير"}
    for agent in agents:
        assert agent["id"]
        assert agent["runs_count"] >= 1
        assert agent["provider"] == "demo"
        assert agent["created_at"]
        assert agent["updated_at"]


def test_agent_crud_lifecycle(client):
    payload = make_agent_payload(
        tools=["calculator", "file_reader", "calculator"],
        memory_enabled=False,
        memory_window=0,
        max_steps=5,
        max_output_tokens=7000,
    )
    created_response = client.post("/api/agents", json=payload)
    assert created_response.status_code == 201
    created = created_response.json()
    assert created["id"]
    assert created["name"] == "وكيل الاختبار"
    assert created["tools"] == ["calculator", "file_reader"]
    assert created["memory_enabled"] is False
    assert created["memory_window"] == 0
    assert created["max_steps"] == 5
    assert created["max_output_tokens"] == 7000
    assert created["color"] == "sky"
    assert created["icon"] == "calculator"
    assert created["runs_count"] == 0

    agent_id = created["id"]
    fetched = client.get(f"/api/agents/{agent_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "وكيل الاختبار"

    patched = client.patch(
        f"/api/agents/{agent_id}",
        json={
            "name": "وكيل معدّل",
            "tools": ["database_lookup"],
            "memory_enabled": True,
            "memory_window": 2,
            "max_output_tokens": 3000,
        },
    )
    assert patched.status_code == 200
    updated = patched.json()
    assert updated["name"] == "وكيل معدّل"
    assert updated["tools"] == ["database_lookup"]
    assert updated["memory_enabled"] is True
    assert updated["memory_window"] == 2
    assert updated["max_output_tokens"] == 3000
    assert updated["provider"] == "demo"

    deleted = client.delete(f"/api/agents/{agent_id}")
    assert deleted.status_code == 200
    assert "تم حذف الوكيل" in deleted.json()["message"]

    assert client.get(f"/api/agents/{agent_id}").status_code == 404
    assert client.patch(f"/api/agents/{agent_id}", json={"name": "مرة أخرى"}).status_code == 404
    assert client.delete(f"/api/agents/{agent_id}").status_code == 404


def test_agent_creation_defaults(client):
    minimal = {
        "name": "وكيل مختصر",
        "instructions": "تعليمات كافية لاجتياز التحقق الأدنى في الخادم.",
    }
    response = client.post("/api/agents", json=minimal)
    assert response.status_code == 201
    agent = response.json()
    assert agent["description"] == ""
    assert agent["provider"] == "demo"
    assert agent["model"] == "demo-agent"
    assert agent["tools"] == []
    assert agent["max_steps"] == 6
    assert agent["unlimited_steps"] is False
    assert agent["max_output_tokens"] == 0
    assert agent["memory_enabled"] is True
    assert agent["memory_window"] == 3
    assert agent["unlimited_memory"] is False
    assert agent["color"] == "teal"
    assert agent["icon"] == "sparkles"


def test_agent_instructions_are_optional_and_unlimited_flags_persist(client):
    from backend.app.runtime.prompts import build_system_prompt
    from backend.app.schemas import AgentOut

    minimal = client.post("/api/agents", json={"name": "وكيل بلا تعليمات"})
    assert minimal.status_code == 201, minimal.text
    agent = minimal.json()
    assert agent["instructions"] == ""
    assert agent["unlimited_steps"] is False
    assert agent["unlimited_memory"] is False
    prompt = build_system_prompt(AgentOut(**agent), [], memory_block="", skills=[])
    assert "مساعد دعم عام" in prompt
    assert "توجيهك العام (لم يضف المستخدم تعليمات مخصصة)" in prompt
    assert "تعليماتك المخصصة (الأولوية العليا ضمن قواعد المنصة)" not in prompt

    unlimited = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل بلا حدود",
            instructions="   ",
            max_steps=3,
            memory_window=2,
            unlimited_steps=True,
            unlimited_memory=True,
        ),
    )
    assert unlimited.status_code == 201, unlimited.text
    created = unlimited.json()
    assert created["instructions"] == ""
    assert created["max_steps"] == 3
    assert created["unlimited_steps"] is True
    assert created["memory_window"] == 2
    assert created["unlimited_memory"] is True

    cleared = client.patch(
        f"/api/agents/{created['id']}",
        json={"instructions": "", "unlimited_steps": False, "unlimited_memory": False},
    )
    assert cleared.status_code == 200, cleared.text
    updated = cleared.json()
    assert updated["instructions"] == ""
    assert updated["unlimited_steps"] is False
    assert updated["unlimited_memory"] is False

    custom = client.patch(
        f"/api/agents/{created['id']}",
        json={"instructions": "  أنت وكيل مخصص للدعم الفني.  "},
    )
    assert custom.status_code == 200
    assert custom.json()["instructions"] == "أنت وكيل مخصص للدعم الفني."


def test_unlimited_steps_allows_more_tool_rounds_than_max_steps(client, monkeypatch):
    from backend.app.runtime import graph as graph_module
    from backend.app.runtime.providers import LLMResponse, ToolCall

    client.put("/api/providers/openai", json={"api_key": "sk-test-unlimited-steps-1234"})
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل خطوات بلا حد",
            provider="openai",
            model="gpt-6.3-astra",
            tools=["calculator"],
            max_steps=2,
            unlimited_steps=True,
            memory_enabled=False,
            memory_window=0,
        ),
    ).json()

    calls = {"count": 0}

    class FakeAdapter:
        async def complete(self, messages, tools):
            calls["count"] += 1
            if calls["count"] <= 5:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id=f"call_round_{calls['count']}",
                            name="calculator",
                            arguments={"expression": "1 + 1"},
                        )
                    ],
                    input_tokens=4,
                    output_tokens=2,
                    model_used="gpt-6.3-astra",
                )
            return LLMResponse(
                content="أنجزت المهمة بعد عدة جولات أدوات.",
                input_tokens=4,
                output_tokens=6,
                model_used="gpt-6.3-astra",
            )

    monkeypatch.setattr(graph_module, "get_adapter", lambda *args, **kwargs: FakeAdapter())
    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "نفّذ خمس جولات أدوات ثم أجب."},
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["llm_calls"] == 6
    assert run["tool_calls"] == 5
    assert len([step for step in run["steps"] if step.get("type") == "tool"]) == 5
    llm_meta = next(step["meta"] for step in run["steps"] if step.get("type") == "llm")
    assert llm_meta["unlimited_steps"] is True
    assert llm_meta["tool_rounds_limit"] is None


def test_unlimited_memory_passes_all_completed_runs(client):
    from backend.app.repositories import create_run, get_agent, get_recent_memory_runs

    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل ذاكرة بلا حد",
            memory_enabled=True,
            memory_window=1,
            unlimited_memory=True,
            max_steps=2,
        ),
    ).json()
    stored_agent = get_agent(agent["id"])
    assert stored_agent is not None
    for index in range(3):
        create_run(
            agent=stored_agent,
            task=f"مهمة ذاكرة رقم {index + 1}",
            status="completed",
            final_output=f"خلاصة المهمة رقم {index + 1}",
            error=None,
            steps=[],
            llm_calls=1,
            tool_calls=0,
            input_tokens=10,
            output_tokens=5,
            cost_usd=0.0,
            duration_ms=10,
        )
    # تشغيل فاشل لا يدخل في الذاكرة.
    create_run(
        agent=stored_agent,
        task="مهمة فاشلة",
        status="failed",
        final_output="",
        error="فشل تجريبي",
        steps=[],
        llm_calls=0,
        tool_calls=0,
        input_tokens=0,
        output_tokens=0,
        cost_usd=0.0,
        duration_ms=5,
    )
    limited = get_recent_memory_runs(agent["id"], 1)
    assert [run.task for run in limited] == ["مهمة ذاكرة رقم 3"]
    unlimited = get_recent_memory_runs(agent["id"], 1, unlimited=True)
    assert [run.task for run in unlimited] == [
        "مهمة ذاكرة رقم 1",
        "مهمة ذاكرة رقم 2",
        "مهمة ذاكرة رقم 3",
    ]
    disabled_agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل ذاكرة محدودة",
            memory_enabled=True,
            memory_window=1,
            unlimited_memory=False,
        ),
    ).json()
    assert get_recent_memory_runs(disabled_agent["id"], 1, unlimited=False) == []


def test_unlimited_memory_is_injected_into_system_prompt(client, monkeypatch):
    from backend.app.repositories import create_run, get_agent
    from backend.app.runtime import graph as graph_module
    from backend.app.runtime.providers import LLMResponse

    client.put("/api/providers/openai", json={"api_key": "sk-test-unlimited-memory-1234"})
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل ذاكرة شاملة",
            provider="openai",
            model="gpt-6.3-astra",
            tools=[],
            memory_enabled=True,
            memory_window=1,
            unlimited_memory=True,
            max_steps=2,
        ),
    ).json()
    stored_agent = get_agent(agent["id"])
    assert stored_agent is not None
    for index in range(3):
        create_run(
            agent=stored_agent,
            task=f"مهمة سابقة رقم {index + 1}",
            status="completed",
            final_output=f"خلاصة سابقة رقم {index + 1}",
            error=None,
            steps=[],
            llm_calls=1,
            tool_calls=0,
            input_tokens=10,
            output_tokens=5,
            cost_usd=0.0,
            duration_ms=10,
        )

    captured: dict[str, str] = {}

    class FakeAdapter:
        async def complete(self, messages, tools):
            captured["system"] = str(messages[0].get("content") or "")
            return LLMResponse(
                content="تمت الإجابة مع استخدام الذاكرة.",
                input_tokens=3,
                output_tokens=5,
                model_used="gpt-6.3-astra",
            )

    monkeypatch.setattr(graph_module, "get_adapter", lambda *args, **kwargs: FakeAdapter())
    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "مهمة جديدة"},
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert "ذاكرة الجلسة" in captured["system"]
    for index in range(1, 4):
        assert f"مهمة سابقة رقم {index}" in captured["system"]
        assert f"خلاصة سابقة رقم {index}" in captured["system"]


def test_agent_validation_rejects_invalid_configuration(client):
    cases = [
        make_agent_payload(name="ا"),
        make_agent_payload(provider="unknown-provider"),
        make_agent_payload(provider="openai", model="bad model"),
        make_agent_payload(model="gpt-4o"),  # نموذج لا يتبع المزوّد التجريبي
        make_agent_payload(tools=["calculator", "hacking_tool"]),
        make_agent_payload(max_steps=99),
        make_agent_payload(max_output_tokens=99999),
        make_agent_payload(max_output_tokens=-1),
        make_agent_payload(memory_window=50),
        make_agent_payload(color="rainbow"),
        make_agent_payload(icon="skull"),
        make_agent_payload(tools=["calculator"] * 13),
    ]
    for payload in cases:
        response = client.post("/api/agents", json=payload)
        assert response.status_code == 422, payload
        assert response.json()["detail"]

    detail = client.post("/api/agents", json=make_agent_payload(provider="unknown-provider")).json()["detail"]
    assert "غير معروف" in detail


def test_update_agent_validation_is_atomic(client):
    agent = agent_by_name(client, "محلّل البيانات")
    before = agent["tools"]
    response = client.patch(f"/api/agents/{agent['id']}", json={"tools": ["not_registered"]})
    assert response.status_code == 422
    assert client.get(f"/api/agents/{agent['id']}").json()["tools"] == before


def test_unknown_agent_returns_arabic_404(client):
    response = client.get("/api/agents/does-not-exist")
    assert response.status_code == 404
    assert response.json()["detail"] == "الوكيل المطلوب غير موجود."
    missing = client.get("/api/route-that-does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "المسار المطلوب غير موجود."


# ------------------------------ تنفيذ المهام ------------------------------


def test_research_run_uses_file_reader_and_records_trace(client):
    agent = agent_by_name(client, "محلّل الأبحاث")
    task = "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازات التي يمكن ترحيلها إلى السنة التالية؟"
    response = client.post("/api/runs", json={"agent_id": agent["id"], "task": task})
    assert response.status_code == 201
    run = response.json()

    assert run["status"] == "completed"
    assert run["error"] is None
    assert run["agent_id"] == agent["id"]
    assert run["agent_name"] == "محلّل الأبحاث"
    assert run["task"] == task
    assert run["provider"] == "demo"
    assert run["model"] == "demo-agent"
    assert run["tool_calls"] == 1
    assert run["llm_calls"] == 2
    assert run["cost_usd"] == 0.0
    assert run["input_tokens"] > 0
    assert run["output_tokens"] > 0

    output = run["final_output"]
    for expected in ("21", "30", "5", "15", "hr_policy.md"):
        assert expected in output
    assert [step["type"] for step in run["steps"]] == ["llm", "tool", "llm", "final"]
    tool_step = run["steps"][1]
    assert tool_step["tool"] == "file_reader"
    assert tool_step["status"] == "success"
    assert tool_step["input"] == {"path": "hr_policy.md", "max_chars": 5000}
    assert '"ok": true' in tool_step["output_preview"]
    assert "hr_policy.md" in tool_step["detail"]
    assert run["steps"][-1]["status"] == "success"

    fetched = client.get(f"/api/runs/{run['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == run


def test_data_analyst_run_queries_database_for_monthly_sales(client):
    agent = agent_by_name(client, "محلّل البيانات")
    response = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "حلّل أداء المبيعات الشهرية لعام 2025 وحدّد أفضل وأضعف الأشهر.",
        },
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["tool_calls"] == 1
    tool_steps = [step for step in run["steps"] if step["type"] == "tool"]
    assert len(tool_steps) == 1
    assert tool_steps[0]["tool"] == "database_lookup"
    assert "database_lookup" in run["steps"][0]["meta"]["chosen_tools"]

    output = run["final_output"]
    for expected in ("2,864,000", "2,735,000", "104.7", "6,360", "ديسمبر", "يناير"):
        assert expected in output


def test_reporting_run_combines_database_and_file_reader(client):
    agent = agent_by_name(client, "مُعدّ التقارير")
    response = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "أعد تقريراً مختصراً عن أداء المبيعات الشهرية مع أبرز المخاطر والتوصيات.",
        },
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["tool_calls"] == 2
    tool_steps = [step for step in run["steps"] if step["type"] == "tool"]
    assert {step["tool"] for step in tool_steps} == {"database_lookup", "file_reader"}
    assert all(step["status"] == "success" for step in tool_steps)
    output = run["final_output"]
    assert "sales_report_2025.md" in output
    assert "2,864,000" in output


def test_calculator_agent_computes_discount(client):
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل الحسابات", tools=["calculator"]),
    ).json()
    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟"},
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["tool_calls"] == 1
    tool_step = next(step for step in run["steps"] if step["type"] == "tool")
    assert tool_step["tool"] == "calculator"
    assert tool_step["input"] == {"expression": "2400 * 15 / 100"}
    assert "360" in run["final_output"]
    assert "360" in tool_step["output_preview"]


def test_agent_without_tools_answers_capability_question(client):
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل بلا أدوات", tools=[]),
    ).json()
    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما الذي تستطيع فعله؟"},
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["tool_calls"] == 0
    assert run["final_output"]
    assert [step["type"] for step in run["steps"]] == ["llm", "final"]


def test_run_with_unconfigured_cloud_provider_fails_gracefully(client):
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل سحابي",
            provider="openai",
            model="gpt-4.1-mini",
            tools=[],
        ),
    ).json()
    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "اكتب ملخصاً قصيراً عن أهمية البيانات."},
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "failed"
    assert run["final_output"] == ""
    assert run["provider"] == "openai"
    assert run["model"] == "gpt-4.1-mini"
    assert "OPENAI_API_KEY" in run["error"]
    assert "غير مهيأ" in run["error"]
    assert run["tool_calls"] == 0
    assert run["steps"][-1]["type"] == "error"
    assert "فشل استدعاء النموذج اللغوي" in run["steps"][-1]["title"]

    failed = client.get("/api/runs", params={"status": "failed"}).json()
    assert failed["total"] == 1
    assert failed["items"][0]["id"] == run["id"]

    stats = client.get("/api/stats").json()
    assert stats["runs_count"] == 5
    assert stats["failed_count"] == 1
    assert stats["completed_count"] == 4
    assert stats["success_rate"] == 80.0


def test_run_validation_and_unknown_agent(client):
    agent = agent_by_name(client, "محلّل الأبحاث")
    empty = client.post("/api/runs", json={"agent_id": agent["id"], "task": "   "})
    assert empty.status_code == 422
    assert "بعض الحقول غير صالحة" in empty.json()["detail"]

    missing = client.post("/api/runs", json={"agent_id": "no-such-agent", "task": "مهمة تجريبية"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "الوكيل المطلوب غير موجود."

    unknown_run = client.get("/api/runs/999999")
    assert unknown_run.status_code == 404
    assert unknown_run.json()["detail"] == "التنفيذ المطلوب غير موجود في السجل."


def test_runs_list_filters_and_seed_history(client):
    all_runs = client.get("/api/runs").json()
    assert all_runs["total"] == 4
    assert len(all_runs["items"]) == 4
    # الأحدث أولاً
    ids = [item["id"] for item in all_runs["items"]]
    assert ids == sorted(ids, reverse=True)
    for run in all_runs["items"]:
        assert run["status"] == "completed"
        assert run["steps"]
        assert run["steps"][-1]["type"] == "final"

    limited = client.get("/api/runs", params={"limit": 2, "offset": 1}).json()
    assert limited["total"] == 4
    assert limited["limit"] == 2
    assert limited["offset"] == 1
    assert len(limited["items"]) == 2
    assert [item["id"] for item in limited["items"]] == ids[1:3]

    analyst = agent_by_name(client, "محلّل البيانات")
    by_agent = client.get("/api/runs", params={"agent_id": analyst["id"]}).json()
    assert by_agent["total"] == 2
    assert all(item["agent_id"] == analyst["id"] for item in by_agent["items"])

    assert client.get("/api/runs", params={"status": "failed"}).json()["total"] == 0
    assert client.get("/api/runs", params={"status": "completed"}).json()["total"] == 4
    assert client.get("/api/runs", params={"status": "bogus"}).status_code == 422
    assert client.get("/api/runs", params={"limit": 0}).status_code == 422


def test_deleting_agent_preserves_run_history(client):
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل مؤقت", tools=["calculator"]),
    ).json()
    run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟"},
    ).json()
    assert client.delete(f"/api/agents/{agent['id']}").status_code == 200

    preserved = client.get(f"/api/runs/{run['id']}")
    assert preserved.status_code == 200
    assert preserved.json()["agent_name"] == "وكيل مؤقت"
    assert preserved.json()["final_output"] == run["final_output"]
    assert client.get("/api/agents").json().__len__() == 3
