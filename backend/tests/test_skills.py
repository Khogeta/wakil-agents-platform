"""اختبارات المرحلة الثانية: المهارات، التحميل الديناميكي، فحص الصلاحيات، والحقن في التعليمات."""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

BACKEND_SKILLS = Path(__file__).resolve().parents[1] / "data" / "skills"


def make_agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل المهارات",
        "description": "وكيل مخصص لاختبار تركيب المهارات.",
        "instructions": "أنت وكيل اختبار عربي دقيق. استخدم الأدوات المصرّح بها ولا تختلق المعلومات.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": ["calculator"],
        "skills": [],
        "max_steps": 6,
        "memory_enabled": True,
        "memory_window": 3,
        "color": "sky",
        "icon": "sparkles",
    }
    payload.update(overrides)
    return payload


def make_skill_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "focus_mode",
        "name": "وضع التركيز",
        "description": "مهارة اختبارية تنظم الإجابة في ثلاث نقاط قصيرة وواضحة.",
        "version": "1.0.0",
        "category": "اختبار",
        "color": "teal",
        "icon": "sparkles",
        "instructions": "ابدأ بثلاث نقاط قصيرة ثم اذكر خطوة تالية واحدة واضحة، وتجنّب الحشو والإطالة.",
        "required_tools": [],
        "examples": ["أعد إجابة مركزة."],
        "tags": ["اختبار", "إيجاز"],
    }
    data.update(overrides)
    return data


def write_skill(directory, *, filename: str | None = None, **overrides: Any):
    data = make_skill_data(**overrides)
    path = directory / (filename or f"{data['id']}.json")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def agent_by_name(client: TestClient, name: str) -> dict[str, Any]:
    agents = client.get("/api/agents").json()
    return next(agent for agent in agents if agent["name"] == name)


@pytest.fixture()
def skills_env(isolated_env, tmp_path, monkeypatch):
    """مجلد مهارات مؤقت قابل للتعديل، يبدأ بنسخة من مهارات البذرة."""
    target = tmp_path / "skills"
    shutil.copytree(BACKEND_SKILLS, target)
    monkeypatch.setenv("WAKIL_SKILLS_DIR", str(target))

    from backend.app.config import get_settings
    from backend.app.skills import reset_skill_cache

    get_settings.cache_clear()
    reset_skill_cache()
    yield target
    get_settings.cache_clear()
    reset_skill_cache()


@pytest.fixture()
def skills_client(skills_env):
    from backend.app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


# ------------------------------ الكتالوج والتحميل ------------------------------


def test_seeded_skill_catalog_loads_four_structured_files(skills_client):
    response = skills_client.get("/api/skills")
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["count"] == 4
    assert catalog["errors"] == []
    assert catalog["loaded_at"]
    skills = {item["id"]: item for item in catalog["items"]}
    assert set(skills) == {
        "research_citation",
        "data_storytelling",
        "executive_summary",
        "calculation_check",
    }
    for skill in skills.values():
        assert skill["name"]
        assert skill["description"]
        assert skill["version"]
        assert skill["category"]
        assert skill["instructions"]
        assert skill["source_file"].endswith(".json")
        assert isinstance(skill["required_tools"], list)
        assert isinstance(skill["tags"], list)
        assert isinstance(skill["examples"], list)
    assert skills["research_citation"]["required_tools"] == ["file_reader"]
    assert skills["data_storytelling"]["required_tools"] == ["database_lookup"]
    assert skills["calculation_check"]["required_tools"] == ["calculator"]
    assert skills["executive_summary"]["required_tools"] == []


def test_seeded_agents_mount_shared_skills(skills_client):
    agents = {agent["name"]: agent for agent in skills_client.get("/api/agents").json()}
    research = agents["محلّل الأبحاث"]
    analyst = agents["محلّل البيانات"]
    reporter = agents["مُعدّ التقارير"]

    assert research["skills"] == ["research_citation", "executive_summary"]
    assert analyst["skills"] == ["data_storytelling", "calculation_check"]
    assert reporter["skills"] == [
        "executive_summary",
        "research_citation",
        "data_storytelling",
    ]
    # المهارة نفسها مركّبة على أكثر من وكيل (قابلة لإعادة الاستخدام)
    assert "research_citation" in research["skills"] and "research_citation" in reporter["skills"]
    assert "data_storytelling" in analyst["skills"] and "data_storytelling" in reporter["skills"]
    assert "executive_summary" in research["skills"] and "executive_summary" in reporter["skills"]


def test_skill_reload_discovers_new_file_and_agent_can_mount_it(skills_client, skills_env):
    write_skill(skills_env, id="focus_mode", filename="focus_mode.json")
    response = skills_client.post("/api/skills/reload")
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["count"] == 5
    assert catalog["errors"] == []
    assert "focus_mode" in {item["id"] for item in catalog["items"]}

    agent_response = skills_client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل التركيز", tools=[], skills=["focus_mode"]),
    )
    assert agent_response.status_code == 201
    assert agent_response.json()["skills"] == ["focus_mode"]

    # إضافة ملف جديد آخر تُلتقط تلقائياً حتى دون نداء إعادة التحميل
    write_skill(
        skills_env,
        id="auto_skill",
        filename="auto_skill.json",
        name="مهارة تلقائية",
        description="مهارة مضافة بعد الإقلاع للتأكد من اكتشاف تغيّر المجلد تلقائياً.",
    )
    auto_catalog = skills_client.get("/api/skills").json()
    assert auto_catalog["count"] == 6
    assert "auto_skill" in {item["id"] for item in auto_catalog["items"]}


def test_skill_loader_reports_bad_files_and_keeps_valid_skills(skills_client, skills_env):
    (skills_env / "broken.json").write_text("{not valid json", encoding="utf-8")
    write_skill(skills_env, id="incomplete", filename="incomplete.json")
    (skills_env / "incomplete.json").write_text('{"id": "incomplete"}', encoding="utf-8")
    write_skill(
        skills_env,
        id="needs_unknown_tool",
        filename="needs_unknown_tool.json",
        required_tools=["nonexistent_tool"],
    )
    duplicate = (skills_env / "research_citation.json").read_text(encoding="utf-8")
    (skills_env / "research_citation_copy.json").write_text(duplicate, encoding="utf-8")

    response = skills_client.get("/api/skills")
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["count"] == 4
    errors = {item["file"]: item["message"] for item in catalog["errors"]}
    assert set(errors) == {
        "broken.json",
        "incomplete.json",
        "needs_unknown_tool.json",
        "research_citation_copy.json",
    }
    assert "JSON" in errors["broken.json"]
    assert "الحقول" in errors["incomplete.json"]
    assert "nonexistent_tool" in errors["needs_unknown_tool.json"]
    assert "مكرّر" in errors["research_citation_copy.json"]
    assert all(item["id"] in {"research_citation", "data_storytelling", "executive_summary", "calculation_check"} for item in catalog["items"])


def test_skill_validation_rejects_invalid_definition(skills_env):
    (skills_env / "bad_id.json").write_text(
        json.dumps(make_skill_data(id="Bad ID"), ensure_ascii=False),
        encoding="utf-8",
    )
    (skills_env / "too_many_tools.json").write_text(
        json.dumps(
            make_skill_data(id="too_many_tools", required_tools=["calculator"] * 9),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    from backend.app.skills import get_skill_catalog

    catalog = get_skill_catalog()
    errors = {item.file: item.message for item in catalog.errors}
    assert set(errors) == {"bad_id.json", "too_many_tools.json"}
    assert "id" in errors["bad_id.json"]
    assert "required_tools" in errors["too_many_tools.json"]


# ------------------------------ فحص الصلاحيات ------------------------------


def test_agent_skill_mount_rejects_missing_or_unpermitted_skills(client):
    missing = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل مهارة مفقودة", tools=["calculator"], skills=["ghost_skill"]),
    )
    assert missing.status_code == 422
    assert "غير موجودة" in missing.json()["detail"]

    unpermitted = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل بلا صلاحية",
            tools=["calculator"],
            skills=["research_citation"],
        ),
    )
    assert unpermitted.status_code == 422
    detail = unpermitted.json()["detail"]
    assert "توثيق المصادر في الملخصات" in detail
    assert "غير مصرّح" in detail
    assert "file_reader" in detail
    assert all(agent["name"] != "وكيل بلا صلاحية" for agent in client.get("/api/agents").json())


def test_agent_skill_mount_requires_every_required_tool(client):
    response = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل ناقص الأدوات",
            tools=["calculator"],
            skills=["calculation_check", "data_storytelling"],
        ),
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "سرد تحليلي للأرقام" in detail
    assert "database_lookup" in detail

    # مهارة لا تتطلب أدوات تُركَّب حتى على وكيل بلا أدوات
    allowed = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل بلا أدوات",
            tools=[],
            skills=["executive_summary"],
        ),
    )
    assert allowed.status_code == 201
    assert allowed.json()["skills"] == ["executive_summary"]


def test_update_rechecks_skill_permissions_atomically(client):
    created = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل مركّب",
            tools=["file_reader"],
            skills=["research_citation", "executive_summary"],
        ),
    )
    assert created.status_code == 201
    agent_id = created.json()["id"]
    assert created.json()["skills"] == ["research_citation", "executive_summary"]

    # إزالة الأداة المطلوبة مع إبقاء المهارة مرفوضة ولا تغيّر الوكيل
    rejected = client.patch(f"/api/agents/{agent_id}", json={"tools": ["calculator"]})
    assert rejected.status_code == 422
    assert "غير مصرّح" in rejected.json()["detail"]
    fetched = client.get(f"/api/agents/{agent_id}").json()
    assert fetched["tools"] == ["file_reader"]
    assert fetched["skills"] == ["research_citation", "executive_summary"]

    # تغيير الأداة والمهارات معاً بشكل متسق مسموح
    updated = client.patch(
        f"/api/agents/{agent_id}",
        json={"tools": ["calculator"], "skills": ["calculation_check"]},
    )
    assert updated.status_code == 200
    assert updated.json()["tools"] == ["calculator"]
    assert updated.json()["skills"] == ["calculation_check"]

    cleared = client.patch(f"/api/agents/{agent_id}", json={"tools": [], "skills": []})
    assert cleared.status_code == 200
    assert cleared.json()["tools"] == []
    assert cleared.json()["skills"] == []


def test_agent_skill_list_is_deduplicated_and_trimmed(client):
    response = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل تنظيف المهارات",
            tools=["file_reader"],
            skills=[" research_citation ", "research_citation", "", "executive_summary"],
        ),
    )
    assert response.status_code == 201
    assert response.json()["skills"] == ["research_citation", "executive_summary"]


def test_runtime_rechecks_skill_permissions_after_skill_change(skills_client, skills_env):
    write_skill(
        skills_env,
        id="focus_mode",
        filename="focus_mode.json",
        required_tools=["calculator"],
    )
    catalog = skills_client.post("/api/skills/reload").json()
    assert catalog["count"] == 5

    agent = skills_client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل التركيز المحسوب",
            tools=["calculator"],
            skills=["focus_mode"],
        ),
    ).json()
    assert agent["skills"] == ["focus_mode"]

    task = "ما قيمة خصم 15% على مبلغ 2400 ريال؟"
    first_run = skills_client.post("/api/runs", json={"agent_id": agent["id"], "task": task}).json()
    assert first_run["status"] == "completed"
    first_llm = next(step for step in first_run["steps"] if step["type"] == "llm")
    assert first_llm["meta"]["skills"] == ["focus_mode"]
    assert "skills_skipped" not in first_llm["meta"]

    # تغيّر ملف المهارة ليطلب أداة غير مفعّلة لدى الوكيل
    write_skill(
        skills_env,
        id="focus_mode",
        filename="focus_mode.json",
        required_tools=["database_lookup"],
    )
    reloaded = skills_client.post("/api/skills/reload").json()
    assert reloaded["count"] == 5

    # أي تعديل على الوكيل يُرفض لأن المهارة المخزّنة لم تعد مصرّحاً بها
    rejected = skills_client.patch(f"/api/agents/{agent['id']}", json={"description": "وصف محدث"})
    assert rejected.status_code == 422
    assert "غير مصرّح" in rejected.json()["detail"]

    # ومع ذلك يستمر التنفيذ بالأدوات المصرّح بها فقط وتُستبعد المهارة من التعليمات
    second_run = skills_client.post("/api/runs", json={"agent_id": agent["id"], "task": task}).json()
    assert second_run["status"] == "completed"
    second_llm = next(step for step in second_run["steps"] if step["type"] == "llm")
    assert second_llm["meta"]["skills"] == []
    skipped = second_llm["meta"]["skills_skipped"]
    assert skipped[0]["id"] == "focus_mode"
    assert "database_lookup" in skipped[0]["reason"]
    tool_steps = [step for step in second_run["steps"] if step["type"] == "tool"]
    assert [step["tool"] for step in tool_steps] == ["calculator"]


def test_runtime_skips_skill_removed_from_library(skills_client, skills_env):
    skill_path = write_skill(skills_env, id="ephemeral_skill", filename="ephemeral_skill.json")
    assert skills_client.post("/api/skills/reload").json()["count"] == 5
    agent = skills_client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل مهارة مؤقتة",
            tools=["calculator"],
            skills=["ephemeral_skill"],
        ),
    ).json()
    assert agent["skills"] == ["ephemeral_skill"]

    skill_path.unlink()
    catalog = skills_client.post("/api/skills/reload").json()
    assert catalog["count"] == 4

    run = skills_client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟"},
    ).json()
    assert run["status"] == "completed"
    llm_step = next(step for step in run["steps"] if step["type"] == "llm")
    assert llm_step["meta"]["skills"] == []
    assert llm_step["meta"]["skills_skipped"][0]["id"] == "ephemeral_skill"
    assert "غير موجودة" in llm_step["meta"]["skills_skipped"][0]["reason"]


# ------------------------------ الحقن في التعليمات والأثر ------------------------------


def test_mounted_skill_instructions_injected_into_system_prompt(client):
    from backend.app.repositories import get_agent as get_saved_agent
    from backend.app.runtime.prompts import build_system_prompt
    from backend.app.skills import validate_skill_mounts
    from backend.app.tools import get_registry

    agent = agent_by_name(client, "محلّل الأبحاث")
    saved = get_saved_agent(agent["id"])
    assert saved is not None
    mounted = validate_skill_mounts(saved.skills, saved.tools)
    assert [skill.id for skill in mounted] == ["research_citation", "executive_summary"]

    tools = get_registry().resolve(saved.tools)
    prompt = build_system_prompt(saved, tools, skills=mounted)
    assert "المهارات المركّبة" in prompt
    assert "توثيق المصادر في الملخصات" in prompt
    assert "صياغة ملخص تنفيذي" in prompt
    assert "اذكر اسم الملف المصدر" in prompt
    assert "لا تمنحك هذه المهارات أي أدوات إضافية" in prompt

    plain_prompt = build_system_prompt(saved, tools, skills=[])
    assert "المهارات المركّبة" not in plain_prompt
    assert "توثيق المصادر في الملخصات" not in plain_prompt


def test_system_prompt_lists_tools_without_duplicating_descriptions(client):
    from backend.app.repositories import get_agent as get_saved_agent
    from backend.app.runtime.prompts import build_system_prompt
    from backend.app.tools import get_registry

    agent = agent_by_name(client, "محلّل الأبحاث")
    saved = get_saved_agent(agent["id"])
    assert saved is not None
    tools = get_registry().resolve(saved.tools)
    prompt = build_system_prompt(saved, tools, skills=[])
    for tool in tools:
        assert f"{tool.title_ar} ({tool.name})" in prompt
        assert tool.description_ar not in prompt


def test_memory_block_is_clipped_to_save_tokens():
    from backend.app.runtime.graph import _memory_block
    from backend.app.schemas import AgentOut, RunOut

    long_text = "س" * 600
    run = RunOut(
        id=1,
        agent_id="agt_memory",
        agent_name="وكيل الذاكرة",
        task=long_text,
        status="completed",
        final_output=long_text,
        created_at="2026-01-01T00:00:00",
    )
    agent = AgentOut(
        id="agt_memory",
        name="وكيل الذاكرة",
        description="وصف اختبار الذاكرة",
        instructions="تعليمات اختبار الذاكرة",
        provider="demo",
        model="demo-agent",
        tools=[],
        skills=[],
        max_steps=4,
        memory_enabled=True,
        memory_window=3,
        color="teal",
        icon="bot",
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
    )
    block = _memory_block([run], agent)
    assert "ذاكرة الجلسة" in block
    assert "س" * 160 in block
    assert "س" * 321 not in block
    assert len(block) < 800
    assert _memory_block([run], agent.model_copy(update={"memory_enabled": False})) == ""


def test_run_trace_records_mounted_skill_ids(client):
    agent = agent_by_name(client, "محلّل الأبحاث")
    run = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازة التي يمكن ترحيلها إلى السنة التالية؟",
        },
    ).json()
    assert run["status"] == "completed"
    llm_step = next(step for step in run["steps"] if step["type"] == "llm")
    assert llm_step["meta"]["skills"] == ["research_citation", "executive_summary"]
    assert "skills_skipped" not in llm_step["meta"]


def test_agent_payload_persists_skills_in_run_snapshot(client, isolated_env):
    from backend.app.config import get_settings

    created = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل لقطة",
            tools=["file_reader"],
            skills=["research_citation"],
        ),
    ).json()
    run = client.post(
        "/api/runs",
        json={
            "agent_id": created["id"],
            "task": "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازة التي يمكن ترحيلها إلى السنة التالية؟",
        },
    ).json()
    assert run["status"] == "completed"
    with sqlite3.connect(get_settings().db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT agent_snapshot FROM runs WHERE id = ?", (run["id"],)).fetchone()
    assert row is not None
    snapshot = json.loads(row["agent_snapshot"])
    assert snapshot["skills"] == ["research_citation"]


# ------------------------------ ترقية قاعدة البيانات ------------------------------


def test_init_db_migrates_old_agents_table_and_seed_attaches_skills(isolated_env):
    from backend.app.config import get_settings
    from backend.app.db import init_db
    from backend.app.repositories import create_agent, list_agents
    from backend.app.schemas import AgentCreate
    from backend.app.seed import seed_agents

    db_path = get_settings().db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE agents (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            instructions TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT 'demo',
            model TEXT NOT NULL DEFAULT 'demo-agent',
            tools TEXT NOT NULL DEFAULT '[]',
            max_steps INTEGER NOT NULL DEFAULT 6,
            memory_enabled INTEGER NOT NULL DEFAULT 1,
            memory_window INTEGER NOT NULL DEFAULT 3,
            color TEXT NOT NULL DEFAULT 'teal',
            icon TEXT NOT NULL DEFAULT 'sparkles',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO agents (
            id, name, description, instructions, provider, model, tools,
            max_steps, memory_enabled, memory_window, color, icon, created_at, updated_at
        ) VALUES (
            'agt_legacy', 'محلّل الأبحاث', 'وكيل قديم', 'تعليمات وكيل قديم كافية للاختبار.',
            'demo', 'demo-agent', '["file_reader"]', 4, 1, 3, 'teal', 'search',
            '2025-01-01T00:00:00.000Z', '2025-01-01T00:00:00.000Z'
        );
        """
    )
    conn.commit()
    conn.close()

    init_db()

    conn = sqlite3.connect(db_path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(agents)").fetchall()}
    conn.close()
    assert "skills" in columns
    assert "max_output_tokens" in columns

    legacy = list_agents()
    assert len(legacy) == 1
    assert legacy[0].id == "agt_legacy"
    assert legacy[0].skills == []
    assert legacy[0].max_output_tokens == 0

    # بذر الترقية يركّب مهارات البذرة على الوكيل القديم المطابق
    seed_agents()
    upgraded = list_agents()[0]
    assert upgraded.skills == ["research_citation", "executive_summary"]

    created = create_agent(
        AgentCreate(
            name="وكيل جديد بعد الترقية",
            instructions="تعليمات كافية لوكيل اختباري عربي جديد.",
            tools=["calculator"],
            skills=["calculation_check"],
        )
    )
    assert created.skills == ["calculation_check"]
    assert [agent.id for agent in list_agents()] == ["agt_legacy", created.id]
