"""اختبارات المراقبة والتقييم (المرحلة الخامسة): التقييمات، اللوحة، اللقطات الدورية، وتكامل Langfuse."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient


def agent_by_name(client: TestClient, name: str) -> dict[str, Any]:
    agents = client.get("/api/agents").json()
    return next(agent for agent in agents if agent["name"] == name)


def make_agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل مراقبة",
        "description": "وكيل اختبار للمراقبة.",
        "instructions": "أنت وكيل اختبار عربي دقيق يجيب بالعربية.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": [],
        "skills": [],
        "max_steps": 4,
        "max_output_tokens": 0,
        "memory_enabled": False,
        "memory_window": 0,
        "color": "teal",
        "icon": "sparkles",
    }
    payload.update(overrides)
    return payload


def rate_run(client: TestClient, run_id: int, rating: int, note: str = "") -> dict[str, Any]:
    response = client.put(
        f"/api/runs/{run_id}/feedback", json={"rating": rating, "note": note}
    )
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------ تقييم جودة الإجابات ------------------------------


def test_feedback_upsert_update_clear_and_validation(client):
    runs = client.get("/api/runs").json()["items"]
    run_id = runs[0]["id"]
    assert runs[0]["feedback"] is None

    updated = rate_run(client, run_id, 1, "  إجابة دقيقة ومفيدة  ")
    assert updated["status"] == "completed"
    assert updated["feedback"]["rating"] == 1
    assert updated["feedback"]["note"] == "إجابة دقيقة ومفيدة"
    assert updated["feedback"]["updated_at"]

    fetched = client.get(f"/api/runs/{run_id}").json()
    assert fetched["feedback"]["rating"] == 1
    listed = client.get("/api/runs").json()["items"]
    rated_item = next(item for item in listed if item["id"] == run_id)
    assert rated_item["feedback"]["note"] == "إجابة دقيقة ومفيدة"

    changed = rate_run(client, run_id, -1, "")
    assert changed["feedback"]["rating"] == -1
    assert changed["feedback"]["note"] == ""

    assert client.put(f"/api/runs/{run_id}/feedback", json={"rating": 0}).status_code == 422
    assert client.put(f"/api/runs/{run_id}/feedback", json={"rating": 2}).status_code == 422
    assert (
        client.put(f"/api/runs/{run_id}/feedback", json={"rating": 1, "note": "س" * 501}).status_code
        == 422
    )
    missing = client.put("/api/runs/999999/feedback", json={"rating": 1})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "التنفيذ المطلوب غير موجود."

    cleared = client.delete(f"/api/runs/{run_id}/feedback")
    assert cleared.status_code == 200
    assert cleared.json()["feedback"] is None
    assert client.get(f"/api/runs/{run_id}").json()["feedback"] is None
    assert client.delete("/api/runs/999999/feedback").status_code == 404


# ------------------------------ لوحة المراقبة ------------------------------


def test_monitoring_overview_aggregates_runs_quality_and_breakdowns(client):
    # تنفيذ فاشل: مزوّد سحابي بلا مفتاح.
    failed_agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل مزوّد غير مهيأ",
            provider="openai",
            model="gpt-4.1-mini",
            tools=[],
        ),
    ).json()
    failed_run = client.post(
        "/api/runs",
        json={"agent_id": failed_agent["id"], "task": "مهمة ستفشل دون مفتاح."},
    ).json()
    assert failed_run["status"] == "failed"

    # تنفيذ متوقف بانتظار الموافقة البشرية (أداة إنشاء ملف).
    file_agent = client.post(
        "/api/agents",
        json=make_agent_payload(name="وكيل إنشاء ملفات", tools=["file_create"]),
    ).json()
    paused_run = client.post(
        "/api/runs",
        json={"agent_id": file_agent["id"], "task": "اكتب ملف notes.md يحتوي على: مرحباً"},
    ).json()
    assert paused_run["status"] == "awaiting_approval"

    seeded = client.get("/api/runs", params={"limit": 100}).json()["items"]
    completed = [item for item in seeded if item["status"] == "completed"]
    research_id = agent_by_name(client, "محلّل الأبحاث")["id"]
    analyst_id = agent_by_name(client, "محلّل البيانات")["id"]
    research_run = next(item for item in completed if item["agent_id"] == research_id)
    analyst_run = next(item for item in completed if item["agent_id"] == analyst_id)
    rate_run(client, research_run["id"], 1, "ممتاز")
    rate_run(client, analyst_run["id"], -1, "يحتاج تفصيلاً أكثر")

    overview = client.get("/api/monitoring/overview", params={"days": 7}).json()
    assert overview["range_days"] == 7
    assert overview["generated_at"]
    assert len(overview["daily"]) == 7
    assert overview["daily"][-1]["date"] == datetime.now(timezone.utc).date().isoformat()

    totals = overview["totals"]
    assert totals["runs_count"] == 6
    assert totals["completed_count"] == 4
    assert totals["failed_count"] == 1
    assert totals["awaiting_count"] == 1
    assert totals["success_rate"] == 66.7
    assert totals["total_tokens"] == totals["input_tokens"] + totals["output_tokens"]
    assert totals["total_tokens"] > 0
    assert totals["llm_calls"] >= 8
    assert totals["tool_calls"] >= 5
    assert totals["avg_duration_ms"] >= 0
    assert totals["cost_usd"] == 0.0
    assert sum(day["runs"] for day in overview["daily"]) == totals["runs_count"]
    assert overview["daily"][-1]["runs"] == 6

    quality = overview["quality"]
    assert quality["rated_count"] == 2
    assert quality["positive_count"] == 1
    assert quality["negative_count"] == 1
    assert quality["satisfaction_rate"] == 50.0
    assert quality["pending_approvals"] == 1
    assert quality["tool_errors"] == 0
    assert quality["truncated_count"] == 0
    assert quality["truncated_rate"] == 0.0
    assert quality["approvals_approved"] == 0
    assert quality["approvals_rejected"] == 0

    agents = {item["agent_id"]: item for item in overview["agents"]}
    assert len(agents) == 5
    assert sum(item["runs"] for item in overview["agents"]) == 6
    research = agents[agent_by_name(client, "محلّل الأبحاث")["id"]]
    assert research["runs"] == 1
    assert research["success_rate"] == 100.0
    assert research["positive_count"] == 1
    assert research["satisfaction_rate"] == 100.0
    analyst = agents[agent_by_name(client, "محلّل البيانات")["id"]]
    assert analyst["runs"] == 2
    assert analyst["negative_count"] == 1
    assert analyst["satisfaction_rate"] == 0.0
    assert agents[failed_agent["id"]]["failed"] == 1
    assert agents[failed_agent["id"]]["success_rate"] == 0.0

    providers = {(item["provider"], item["model"]): item for item in overview["providers"]}
    demo_provider = providers[("demo", "demo-agent")]
    assert demo_provider["runs"] == 5
    assert demo_provider["completed"] == 4
    assert demo_provider["failed"] == 0
    assert demo_provider["success_rate"] == 80.0
    failed_provider = providers[("openai", "gpt-4.1-mini")]
    assert failed_provider["runs"] == 1
    assert failed_provider["failed"] == 1

    tools = {item["tool"]: item for item in overview["tools"]}
    assert "file_reader" in tools and tools["file_reader"]["calls"] >= 1
    assert "database_lookup" in tools and tools["database_lookup"]["calls"] >= 1
    assert "calculator" in tools and tools["calculator"]["calls"] >= 1

    recent_feedback = overview["recent_feedback"]
    assert len(recent_feedback) == 2
    assert {item["run_id"] for item in recent_feedback} == {research_run["id"], analyst_run["id"]}
    assert {item["note"] for item in recent_feedback} == {"ممتاز", "يحتاج تفصيلاً أكثر"}

    recent_failures = overview["recent_failures"]
    assert len(recent_failures) == 1
    assert recent_failures[0]["run_id"] == failed_run["id"]
    assert "OPENAI_API_KEY" in recent_failures[0]["error"]

    assert overview["snapshots"]
    assert any(snapshot["source"] == "scheduled" for snapshot in overview["snapshots"])

    assert client.get("/api/monitoring/overview", params={"days": 0}).status_code == 422
    assert client.get("/api/monitoring/overview", params={"days": 91}).status_code == 422


def test_manual_snapshot_respects_time_window_and_lists_newest_first(client):
    from backend.app.repositories import create_run, list_agents

    old_agent = list_agents()[0]
    create_run(
        agent=old_agent,
        task="مهمة قديمة خارج النافذة",
        status="completed",
        final_output="نتيجة قديمة",
        error=None,
        steps=[],
        llm_calls=1,
        tool_calls=0,
        input_tokens=1000,
        output_tokens=500,
        cost_usd=1.5,
        duration_ms=500,
        created_at="2020-01-01T00:00:00.000Z",
    )
    response = client.post("/api/monitoring/snapshots", params={"window_hours": 24})
    assert response.status_code == 201, response.text
    snapshot = response.json()
    assert snapshot["source"] == "manual"
    assert snapshot["window_hours"] == 24
    assert snapshot["runs_count"] == 4
    assert snapshot["completed_count"] == 4
    assert snapshot["failed_count"] == 0
    assert snapshot["awaiting_count"] == 0
    assert snapshot["success_rate"] == 100.0
    assert snapshot["total_tokens"] > 0
    assert snapshot["cost_usd"] == 0.0
    assert snapshot["rated_count"] == 0
    assert snapshot["satisfaction_rate"] == 0.0
    assert snapshot["captured_at"]

    listed = client.get("/api/monitoring/snapshots", params={"limit": 50}).json()
    assert listed[0]["id"] == snapshot["id"]
    assert {"scheduled", "manual"} <= {item["source"] for item in listed}

    recent_overview = client.get("/api/monitoring/overview", params={"days": 7}).json()
    assert recent_overview["totals"]["runs_count"] == 4
    assert recent_overview["totals"]["cost_usd"] == 0.0

    assert (
        client.post("/api/monitoring/snapshots", params={"window_hours": 0}).status_code == 422
    )
    assert (
        client.post("/api/monitoring/snapshots", params={"window_hours": 721}).status_code == 422
    )
    assert (
        client.get("/api/monitoring/snapshots", params={"limit": 0}).status_code == 422
    )


# ------------------------------ إعدادات Langfuse ------------------------------


def test_langfuse_settings_validation_masking_and_persistence(client):
    initial = client.get("/api/monitoring/langfuse")
    assert initial.status_code == 200
    data = initial.json()
    assert data["enabled"] is False
    assert data["configured"] is False
    assert data["source"] == "none"
    assert data["saved_in_app"] is False
    assert data["host"] == "https://cloud.langfuse.com"
    assert data["public_key"] == ""
    assert data["has_secret_key"] is False
    assert data["secret_key_masked"] == ""
    assert data["pending_export_count"] == 4

    bad_host = client.put(
        "/api/monitoring/langfuse",
        json={"enabled": False, "host": "ftp://langfuse.local"},
    )
    assert bad_host.status_code == 422
    assert "Langfuse" in bad_host.json()["detail"]

    enable_without_keys = client.put(
        "/api/monitoring/langfuse",
        json={"enabled": True, "host": "https://langfuse.example.com", "public_key": ""},
    )
    assert enable_without_keys.status_code == 422
    assert "Public Key" in enable_without_keys.json()["detail"]

    secret = "sk-lf-super-secret-9876"
    saved = client.put(
        "/api/monitoring/langfuse",
        json={
            "enabled": True,
            "host": " https://langfuse.example.com/ ",
            "public_key": "pk-lf-test-1234",
            "secret_key": secret,
        },
    )
    assert saved.status_code == 200, saved.text
    assert secret not in saved.text
    body = saved.json()
    assert body["enabled"] is True
    assert body["configured"] is True
    assert body["host"] == "https://langfuse.example.com"
    assert body["public_key"] == "pk-lf-test-1234"
    assert body["has_secret_key"] is True
    assert body["secret_key_masked"].endswith("9876")
    assert body["secret_key_masked"] != secret
    assert body["saved_in_app"] is True
    assert body["source"] == "app"
    assert body["pending_export_count"] == 4

    # تحديث الحقول دون إرسال السر يحافظ على السر المحفوظ.
    updated = client.put(
        "/api/monitoring/langfuse",
        json={
            "enabled": False,
            "host": "https://langfuse.example.com",
            "public_key": "pk-lf-test-1234",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False
    assert updated.json()["configured"] is True
    assert updated.json()["has_secret_key"] is True
    assert updated.json()["secret_key_masked"].endswith("9876")
    assert secret not in updated.text

    listed = client.get("/api/monitoring/langfuse")
    assert secret not in listed.text
    assert listed.json()["has_secret_key"] is True

    bad_secret = client.put(
        "/api/monitoring/langfuse",
        json={
            "enabled": False,
            "host": "https://langfuse.example.com",
            "public_key": "pk-lf-test-1234",
            "secret_key": "secret with spaces",
        },
    )
    assert bad_secret.status_code == 422

    removed = client.delete("/api/monitoring/langfuse")
    assert removed.status_code == 200
    assert removed.json()["saved_in_app"] is False
    assert removed.json()["configured"] is False
    assert removed.json()["source"] == "none"


def test_init_db_upgrades_legacy_runs_and_creates_monitoring_tables(isolated_env):
    import sqlite3

    from backend.app.config import get_settings
    from backend.app.db import init_db
    from backend.app.repositories import get_run, set_run_feedback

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
    conn.execute(
        "INSERT INTO runs (agent_id, agent_name, agent_snapshot, task, status, created_at) "
        "VALUES ('agt_legacy', 'وكيل قديم', '{}', 'مهمة قديمة', 'completed', '2026-01-01T00:00:00.000Z')"
    )
    conn.commit()
    conn.close()

    init_db()

    with sqlite3.connect(settings.db_path) as check:
        run_columns = {row[1] for row in check.execute("PRAGMA table_info(runs)").fetchall()}
        tables = {
            row[0]
            for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
    assert {
        "internal_state",
        "pending_approval",
        "feedback_rating",
        "feedback_note",
        "feedback_at",
    } <= run_columns
    assert {"metrics_snapshots", "langfuse_settings", "langfuse_exports"} <= tables

    updated = set_run_feedback(1, 1, "ترقية ناجحة")
    assert updated is not None
    assert updated.feedback is not None
    assert updated.feedback.rating == 1
    assert updated.feedback.note == "ترقية ناجحة"
    assert get_run(1).feedback.note == "ترقية ناجحة"  # type: ignore[union-attr]


def test_langfuse_env_fallback(isolated_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-env-1111")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-env-secret-2222")
    monkeypatch.setenv("LANGFUSE_HOST", "https://langfuse.env.example/")
    from backend.app.config import get_settings
    from backend.app.main import create_app

    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        response = client.get("/api/monitoring/langfuse")
        assert response.status_code == 200
        assert "sk-lf-env-secret-2222" not in response.text
        data = response.json()
        assert data["enabled"] is True
        assert data["configured"] is True
        assert data["source"] == "env"
        assert data["saved_in_app"] is False
        assert data["host"] == "https://langfuse.env.example"
        assert data["public_key"] == "pk-lf-env-1111"
        assert data["secret_key_masked"].endswith("2222")


# ------------------------------ اختبار الاتصال والتصدير ------------------------------


class FakeResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.content = b"{}"

    def json(self) -> Any:
        return self._payload


class _FakeLangfuseHttp:
    """عميل HTTP وهمي لتسجيل طلبات Langfuse والتحكم في استجاباتها."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.get_response = FakeResponse(200, {"data": []})
        self.post_responses: list[FakeResponse] = []

    def client_class(self):
        owner = self

        class FakeAsyncClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args: Any) -> bool:
                return False

            async def get(self, url: str, auth: Any = None, **kwargs: Any) -> FakeResponse:
                owner.calls.append({"method": "GET", "url": url, "auth": auth, "json": None})
                return owner.get_response

            async def post(
                self,
                url: str,
                json: Any = None,
                auth: Any = None,
                **kwargs: Any,
            ) -> FakeResponse:
                owner.calls.append({"method": "POST", "url": url, "auth": auth, "json": json})
                if owner.post_responses:
                    return owner.post_responses.pop(0)
                return FakeResponse(207, {"successes": [], "errors": []})

        return FakeAsyncClient


def _save_langfuse(client: TestClient, *, enabled: bool = False) -> None:
    response = client.put(
        "/api/monitoring/langfuse",
        json={
            "enabled": enabled,
            "host": "https://langfuse.example.com",
            "public_key": "pk-lf-test-1234",
            "secret_key": "sk-lf-secret-9876",
        },
    )
    assert response.status_code == 200, response.text


def test_langfuse_connection_test_export_payload_retry_and_metrics(
    client, monkeypatch: pytest.MonkeyPatch
):
    from backend.app.monitoring import langfuse as langfuse_module

    fake = _FakeLangfuseHttp()
    monkeypatch.setattr(langfuse_module.httpx, "AsyncClient", fake.client_class())
    _save_langfuse(client, enabled=False)

    # اختبار الاتصال.
    tested = client.post("/api/monitoring/langfuse/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True
    assert "بنجاح" in tested.json()["message"]
    get_call = next(call for call in fake.calls if call["method"] == "GET")
    assert get_call["url"] == "https://langfuse.example.com/api/public/projects"
    assert get_call["auth"] == ("pk-lf-test-1234", "sk-lf-secret-9876")

    # تقييم أحد التنفيذات ليظهر كـ score في Langfuse.
    runs = client.get("/api/runs").json()["items"]
    rated_run_id = runs[0]["id"]
    rate_run(client, rated_run_id, 1, "تتبع واضح")

    exported = client.post("/api/monitoring/langfuse/export", params={"limit": 10})
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["attempted"] == 4
    assert body["exported"] == 4
    assert body["failed"] == 0
    assert body["errors"] == []
    post_calls = [call for call in fake.calls if call["method"] == "POST"]
    assert len(post_calls) == 4
    for call in post_calls:
        assert call["url"] == "https://langfuse.example.com/api/public/ingestion"
        assert call["auth"] == ("pk-lf-test-1234", "sk-lf-secret-9876")
        assert isinstance(call["json"]["batch"], list) and call["json"]["batch"]

    # فحص محتوى دفعة أحد التنفيذات (بما فيها تقييم المستخدم).
    batches = [call["json"]["batch"] for call in post_calls]
    rated_batch = next(
        batch
        for batch in batches
        if any(event["body"].get("id") == f"wakil-run-{rated_run_id}" for event in batch)
    )
    trace_events = [event for event in rated_batch if event["type"] == "trace-create"]
    assert len(trace_events) == 1
    trace_body = trace_events[0]["body"]
    assert trace_body["id"] == f"wakil-run-{rated_run_id}"
    assert trace_body["name"] == "wakil.run"
    assert trace_body["input"]["task"] == runs[0]["task"]
    assert trace_body["output"]
    assert trace_body["metadata"]["run_id"] == rated_run_id
    assert trace_body["metadata"]["agent_name"] == runs[0]["agent_name"]
    assert trace_body["metadata"]["feedback_rating"] == 1
    assert "wakil" in trace_body["tags"]
    types = {event["type"] for event in rated_batch}
    assert "generation-create" in types
    assert "span-create" in types
    assert "score-create" in types
    generation = next(event for event in rated_batch if event["type"] == "generation-create")
    gen_body = generation["body"]
    assert gen_body["traceId"] == trace_body["id"]
    assert gen_body["model"] == "demo-agent"
    assert gen_body["usage"]["total"] == gen_body["usage"]["input"] + gen_body["usage"]["output"]
    assert generation["body"]["id"].startswith(trace_body["id"])
    score = next(event for event in rated_batch if event["type"] == "score-create")
    assert score["body"]["traceId"] == trace_body["id"]
    assert score["body"]["name"] == "user_feedback"
    assert score["body"]["value"] == 1
    assert score["body"]["comment"] == "تتبع واضح"
    span = next(event for event in rated_batch if event["type"] == "span-create")
    assert span["body"]["traceId"] == trace_body["id"]

    after_export = client.get("/api/monitoring/langfuse").json()
    assert after_export["exported_count"] == 4
    assert after_export["failed_count"] == 0
    assert after_export["pending_export_count"] == 0
    assert after_export["last_export_at"]

    # تصدير مرة أخرى لا يعيد إرسال ما سبق.
    calls_before = len(fake.calls)
    again = client.post("/api/monitoring/langfuse/export", params={"limit": 10})
    assert again.status_code == 200
    assert again.json()["attempted"] == 0
    assert "لا توجد" in again.json()["message"]
    assert len(fake.calls) == calls_before

    # فشل التصدير يُسجَّل ولا يُفقد التنفيذ، ثم يمكن إعادة المحاولة.
    analyst = agent_by_name(client, "محلّل البيانات")
    new_run = client.post(
        "/api/runs",
        json={"agent_id": analyst["id"], "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟"},
    ).json()
    assert new_run["status"] == "completed"
    fake.post_responses = [FakeResponse(500, {})]
    failed = client.post("/api/monitoring/langfuse/export", params={"limit": 10}).json()
    assert failed["attempted"] == 1
    assert failed["exported"] == 0
    assert failed["failed"] == 1
    assert failed["errors"] and "فشل" in failed["errors"][0]
    state = client.get("/api/monitoring/langfuse").json()
    assert state["failed_count"] == 1
    assert state["pending_export_count"] == 1
    assert state["exported_count"] == 4

    retried = client.post("/api/monitoring/langfuse/export", params={"limit": 10}).json()
    assert retried["attempted"] == 1
    assert retried["exported"] == 1
    assert retried["failed"] == 0
    final_state = client.get("/api/monitoring/langfuse").json()
    assert final_state["exported_count"] == 5
    assert final_state["failed_count"] == 0
    assert final_state["pending_export_count"] == 0


def test_langfuse_connection_failures_and_missing_config(
    client, monkeypatch: pytest.MonkeyPatch
):
    from backend.app.monitoring import langfuse as langfuse_module

    # دون إعدادات: الاختبار يعيد ok=false، والتصدير يرفض بخطأ عربي واضح.
    no_config = client.post("/api/monitoring/langfuse/test")
    assert no_config.status_code == 200
    assert no_config.json()["ok"] is False
    assert "Public Key" in no_config.json()["message"]
    export_no_config = client.post("/api/monitoring/langfuse/export")
    assert export_no_config.status_code == 400
    assert "Public Key" in export_no_config.json()["detail"]

    _save_langfuse(client, enabled=False)
    fake = _FakeLangfuseHttp()
    monkeypatch.setattr(langfuse_module.httpx, "AsyncClient", fake.client_class())

    fake.get_response = FakeResponse(401, {})
    unauthorized = client.post("/api/monitoring/langfuse/test")
    assert unauthorized.status_code == 200
    assert unauthorized.json()["ok"] is False
    assert "بيانات الاعتماد" in unauthorized.json()["message"]

    fake.get_response = FakeResponse(404, {})
    not_found = client.post("/api/monitoring/langfuse/test")
    assert not_found.json()["ok"] is False
    assert "العنوان" in not_found.json()["message"]

    fake.get_response = FakeResponse(500, {})
    server_error = client.post("/api/monitoring/langfuse/test")
    assert server_error.json()["ok"] is False
    assert "500" in server_error.json()["message"]

    # 207 مع أخطاء في الأحداث يُعتبر فشلاً في التصدير.
    fake.post_responses = [
        FakeResponse(207, {"successes": [], "errors": [{"message": "invalid event"}]})
    ]
    failed = client.post("/api/monitoring/langfuse/export", params={"limit": 1}).json()
    assert failed["attempted"] == 1
    assert failed["failed"] == 1
    assert failed["errors"] and "invalid event" in failed["errors"][0]


def test_langfuse_auto_export_only_when_enabled_and_never_breaks_runs(
    client, monkeypatch: pytest.MonkeyPatch
):
    from backend.app.monitoring import langfuse as langfuse_module

    fake = _FakeLangfuseHttp()
    monkeypatch.setattr(langfuse_module.httpx, "AsyncClient", fake.client_class())
    analyst = agent_by_name(client, "محلّل البيانات")
    task = "ما قيمة خصم 15% على مبلغ 2400 ريال؟"

    # غير مفعّل: لا تصدير تلقائي.
    _save_langfuse(client, enabled=False)
    first_run = client.post("/api/runs", json={"agent_id": analyst["id"], "task": task}).json()
    assert first_run["status"] == "completed"
    assert [call for call in fake.calls if call["method"] == "POST"] == []
    assert client.get("/api/monitoring/langfuse").json()["exported_count"] == 0

    # مفعّل: يُصدَّر التنفيذ الجديد تلقائياً بعد اكتماله.
    _save_langfuse(client, enabled=True)
    second_run = client.post("/api/runs", json={"agent_id": analyst["id"], "task": task}).json()
    assert second_run["status"] == "completed"
    auto_calls = [call for call in fake.calls if call["method"] == "POST"]
    assert len(auto_calls) == 1
    batch = auto_calls[0]["json"]["batch"]
    assert batch[0]["type"] == "trace-create"
    assert batch[0]["body"]["id"] == f"wakil-run-{second_run['id']}"
    state = client.get("/api/monitoring/langfuse").json()
    assert state["exported_count"] == 1
    assert state["pending_export_count"] == 5
    assert state["failed_count"] == 0

    # فشل Langfuse لا يُفشل المهمة نفسها، ويُسجَّل كتصدير فاشل قابل لإعادة المحاولة.
    fake.post_responses = [FakeResponse(503, {})]
    third_run = client.post("/api/runs", json={"agent_id": analyst["id"], "task": task}).json()
    assert third_run["status"] == "completed"
    assert third_run["final_output"]
    after_failure = client.get("/api/monitoring/langfuse").json()
    assert after_failure["exported_count"] == 1
    assert after_failure["failed_count"] == 1
    assert after_failure["pending_export_count"] == 6
