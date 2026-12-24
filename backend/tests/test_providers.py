"""اختبارات إعدادات اتصال المزوّدين المدخلة من داخل التطبيق."""
from __future__ import annotations

from backend.app.runtime import openai_adapter, provider_probe


def _provider(client, provider_id: str) -> dict:
    return {item["id"]: item for item in client.get("/api/providers").json()}[provider_id]


def _agent_payload(**overrides) -> dict:
    payload = {
        "name": "وكيل محلي",
        "description": "",
        "instructions": "أنت وكيل محلي يجيب بالعربية اعتماداً على نموذج يعمل على الجهاز.",
        "provider": "ollama",
        "model": "llama3.2",
        "tools": [],
        "skills": [],
        "max_steps": 4,
        "memory_enabled": True,
        "memory_window": 3,
        "color": "teal",
        "icon": "bot",
    }
    payload.update(overrides)
    return payload


class _FakeResponse:
    def __init__(self, status_code: int, payload: object = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


def test_provider_catalog_exposes_in_app_connection_fields(client):
    providers = {item["id"]: item for item in client.get("/api/providers").json()}

    openai = providers["openai"]
    assert openai["configured"] is False
    assert openai["key_source"] is None
    assert openai["key_masked"] == ""
    assert openai["base_url"] == "https://api.openai.com/v1"
    assert openai["saved_in_app"] is False
    assert openai["supports_base_url"] is False
    assert openai["supports_custom_models"] is False
    assert "صفحة «المزوّدون»" in openai["key_hint_ar"]
    assert "OPENAI_API_KEY" in openai["key_hint_ar"]

    ollama = providers["ollama"]
    assert ollama["configured"] is True
    assert ollama["requires_key"] is False
    assert ollama["supports_base_url"] is True
    assert ollama["supports_custom_models"] is True
    assert ollama["base_url"] == "http://localhost:11434/v1"
    assert ollama["custom_models"] == []

    demo = providers["demo"]
    assert demo["configured"] is True
    assert demo["saved_in_app"] is False
    assert demo["base_url"] == ""


def test_save_cloud_key_from_app_without_env_and_never_expose_full_key(client):
    secret = "sk-test-app-secret-987654"
    response = client.put("/api/providers/openai", json={"api_key": secret})
    assert response.status_code == 200
    data = response.json()
    assert data["configured"] is True
    assert data["key_source"] == "app"
    assert data["saved_in_app"] is True
    assert data["key_masked"].endswith("7654")
    assert secret not in response.text

    listed = client.get("/api/providers")
    assert listed.status_code == 200
    assert secret not in listed.text
    openai = _provider(client, "openai")
    assert openai["key_source"] == "app"
    assert openai["key_masked"] == "••••••••7654"
    assert secret not in client.get("/api/agents").text


def test_replace_and_delete_saved_cloud_key(client):
    client.put("/api/providers/deepseek", json={"api_key": "sk-deepseek-first-1111"})
    replaced = client.put(
        "/api/providers/deepseek",
        json={"api_key": "sk-deepseek-second-2222"},
    ).json()
    assert replaced["key_masked"].endswith("2222")
    assert replaced["key_source"] == "app"

    deleted = client.delete("/api/providers/deepseek")
    assert deleted.status_code == 200
    body = deleted.json()
    assert body["configured"] is False
    assert body["key_source"] is None
    assert body["key_masked"] == ""
    assert body["saved_in_app"] is False

    again = client.delete("/api/providers/deepseek")
    assert again.status_code == 404
    assert "لا توجد إعدادات محفوظة" in again.json()["detail"]


def test_env_key_remains_optional_fallback_and_app_key_wins(client, monkeypatch):
    from backend.app.config import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-fallback-5555")
    get_settings.cache_clear()
    try:
        env_state = _provider(client, "openai")
        assert env_state["configured"] is True
        assert env_state["key_source"] == "env"
        assert env_state["saved_in_app"] is False
        assert env_state["key_masked"] == "••••••••5555"

        app_state = client.put(
            "/api/providers/openai",
            json={"api_key": "sk-app-override-6666"},
        ).json()
        assert app_state["key_source"] == "app"
        assert app_state["key_masked"].endswith("6666")

        removed = client.delete("/api/providers/openai").json()
        assert removed["configured"] is True
        assert removed["key_source"] == "env"
        assert removed["key_masked"].endswith("5555")
    finally:
        get_settings.cache_clear()


def test_ollama_endpoint_and_custom_models_from_app(client):
    response = client.put(
        "/api/providers/ollama",
        json={
            "base_url": " http://192.168.1.20:11434/v1/ ",
            "custom_models": ["qwen2.5:14b", "qwen2.5:14b", " llama3.2:latest "],
        },
    )
    assert response.status_code == 200
    ollama = response.json()
    assert ollama["configured"] is True
    assert ollama["saved_in_app"] is True
    assert ollama["base_url"] == "http://192.168.1.20:11434/v1"
    assert ollama["custom_models"] == ["qwen2.5:14b", "llama3.2:latest"]
    assert "qwen2.5:14b" in ollama["models"]
    assert "llama3.2" in ollama["models"]

    created = client.post(
        "/api/agents",
        json=_agent_payload(provider="ollama", model="qwen2.5:14b"),
    )
    assert created.status_code == 201
    assert created.json()["provider"] == "ollama"
    assert created.json()["model"] == "qwen2.5:14b"

    deleted = client.delete("/api/providers/ollama").json()
    assert deleted["base_url"] == "http://localhost:11434/v1"
    assert deleted["custom_models"] == []
    assert deleted["saved_in_app"] is False

    rejected = client.post(
        "/api/agents",
        json=_agent_payload(provider="ollama", model="qwen2.5:14b"),
    )
    assert rejected.status_code == 422
    assert "غير متاح" in rejected.json()["detail"]


def test_provider_settings_validation_and_unknowns(client):
    unknown = client.put("/api/providers/nope", json={"api_key": "sk-anything-12345"})
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "مزوّد النموذج المطلوب غير موجود."

    demo = client.put("/api/providers/demo", json={"api_key": "sk-anything-12345"})
    assert demo.status_code == 400
    assert "المحاكي" in demo.json()["detail"]

    missing = client.put("/api/providers/openai", json={})
    assert missing.status_code == 422
    assert "أدخل مفتاح" in missing.json()["detail"]

    spaced = client.put("/api/providers/openai", json={"api_key": "sk bad key 1234"})
    assert spaced.status_code == 422
    assert "مسافات" in spaced.json()["detail"]

    short = client.put("/api/providers/openai", json={"api_key": "sk-1"})
    assert short.status_code == 422
    assert "قصير" in short.json()["detail"]

    bad_url = client.put("/api/providers/ollama", json={"base_url": "ftp://localhost:11434/v1"})
    assert bad_url.status_code == 422
    assert "عنوان خدمة Ollama" in bad_url.json()["detail"]

    missing_url = client.put("/api/providers/ollama", json={"custom_models": ["llama3.2"]})
    assert missing_url.status_code == 422
    assert "أدخل عنوان خدمة Ollama" in missing_url.json()["detail"]

    bad_model = client.put(
        "/api/providers/ollama",
        json={"base_url": "http://localhost:11434/v1", "custom_models": ["bad model name"]},
    )
    assert bad_model.status_code == 422
    assert "اسم النموذج" in bad_model.json()["detail"]

    demo_delete = client.delete("/api/providers/demo")
    assert demo_delete.status_code == 400


def test_provider_connection_endpoint_success_auth_failure_and_network(client, monkeypatch):
    demo = client.post("/api/providers/demo/test")
    assert demo.status_code == 200
    assert demo.json()["ok"] is True
    assert "المحاكي التجريبي" in demo.json()["message"]

    unconfigured = client.post("/api/providers/openai/test")
    assert unconfigured.status_code == 400
    assert "أضف مفتاح" in unconfigured.json()["detail"]

    client.put("/api/providers/openai", json={"api_key": "sk-valid-test-key-1234"})
    captured: dict = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _FakeResponse(200, {"data": [{"id": "gpt-4.1-mini"}]})

    monkeypatch.setattr(provider_probe.httpx, "get", fake_get)
    ok = client.post("/api/providers/openai/test")
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True
    assert "الاتصال ناجح" in body["message"]
    assert captured["url"] == "https://api.openai.com/v1/models"
    assert captured["headers"]["Authorization"] == "Bearer sk-valid-test-key-1234"

    monkeypatch.setattr(
        provider_probe.httpx,
        "get",
        lambda *_args, **_kwargs: _FakeResponse(401, {"error": "invalid"}),
    )
    bad = client.post("/api/providers/openai/test")
    assert bad.status_code == 400
    assert "رفض مزوّد" in bad.json()["detail"]

    def raise_connect(*_args, **_kwargs):
        raise provider_probe.httpx.ConnectError("boom")

    monkeypatch.setattr(provider_probe.httpx, "get", raise_connect)
    offline = client.post("/api/providers/openai/test")
    assert offline.status_code == 400
    assert "تعذّر الاتصال" in offline.json()["detail"]


def test_ollama_probe_discovers_installed_models(client, monkeypatch):
    client.put(
        "/api/providers/ollama",
        json={"base_url": "http://127.0.0.1:11434/v1", "custom_models": []},
    )
    captured: dict = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return _FakeResponse(
            200,
            {"data": [{"id": "qwen2.5:14b"}, {"id": "llama3.2:latest"}, {"id": "mistral"}]},
        )

    monkeypatch.setattr(provider_probe.httpx, "get", fake_get)
    response = client.post("/api/providers/ollama/test")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert "Ollama" in body["message"]
    assert body["available_models"] == ["qwen2.5:14b", "llama3.2:latest", "mistral"]
    assert captured["url"] == "http://127.0.0.1:11434/v1/models"
    assert captured["headers"]["Authorization"] == "Bearer ollama"


def test_local_base_url_normalization_for_lmstudio_and_full_endpoints():
    from backend.app.runtime.providers import normalize_local_base_url

    assert normalize_local_base_url("http://localhost:1234/api/v1/chat") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:1234/api/v1/chat/") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:1234/api/v1/models") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:1234/v1/chat/completions") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:1234/v1/models") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:1234") == "http://localhost:1234/v1"
    assert normalize_local_base_url("http://localhost:11434/api/chat") == "http://localhost:11434/v1"
    assert normalize_local_base_url("http://localhost:11434/v1/") == "http://localhost:11434/v1"
    assert normalize_local_base_url("https://gateway.example.com/openai/v1") == "https://gateway.example.com/openai/v1"


def test_lmstudio_url_is_normalized_saved_and_used_for_probe_and_runtime(client, monkeypatch):
    saved = client.put(
        "/api/providers/ollama",
        json={"base_url": "http://localhost:1234/api/v1/chat", "custom_models": ["google/gemma-3-4b"]},
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["base_url"] == "http://localhost:1234/v1"
    assert "google/gemma-3-4b" in body["models"]

    captured: dict = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        return _FakeResponse(200, {"data": [{"id": "google/gemma-3-4b"}]})

    monkeypatch.setattr(provider_probe.httpx, "get", fake_get)
    result = client.post("/api/providers/ollama/test")
    assert result.status_code == 200
    data = result.json()
    assert data["ok"] is True
    assert data["available_models"] == ["google/gemma-3-4b"]
    assert captured["url"] == "http://localhost:1234/v1/models"
    assert "Ollama / LM Studio" in data["message"]

    class FakeChatOpenAI:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(openai_adapter, "ChatOpenAI", FakeChatOpenAI)
    from backend.app.runtime.providers import get_adapter

    get_adapter("ollama", "google/gemma-3-4b")._build_client()
    assert captured["base_url"] == "http://localhost:1234/v1"
    assert captured["model"] == "google/gemma-3-4b"
    assert captured["api_key"] == "ollama"


def test_local_probe_404_explains_base_url_and_reads_lmstudio_models(client, monkeypatch):
    client.put(
        "/api/providers/ollama",
        json={"base_url": "http://localhost:1234/v1", "custom_models": []},
    )
    monkeypatch.setattr(
        provider_probe.httpx,
        "get",
        lambda *_args, **_kwargs: _FakeResponse(404, {"error": "Unexpected endpoint or method."}),
    )
    bad = client.post("/api/providers/ollama/test")
    assert bad.status_code == 400
    detail = bad.json()["detail"]
    assert "http://localhost:1234/v1" in detail
    assert "/api/v1/chat" in detail

    monkeypatch.setattr(
        provider_probe.httpx,
        "get",
        lambda *_args, **_kwargs: _FakeResponse(200, {"models": [{"key": "google/gemma-3-4b"}]}),
    )
    ok = client.post("/api/providers/ollama/test")
    assert ok.status_code == 200
    assert ok.json()["available_models"] == ["google/gemma-3-4b"]


def test_runtime_uses_app_saved_key_and_ollama_endpoint(client, monkeypatch):
    client.put("/api/providers/openai", json={"api_key": "sk-app-key-runtime-9999"})
    captured: dict = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(openai_adapter, "ChatOpenAI", FakeChatOpenAI)
    from backend.app.runtime.providers import get_adapter

    adapter = get_adapter("openai", "gpt-4.1-mini")
    adapter._build_client()
    assert captured["api_key"] == "sk-app-key-runtime-9999"
    assert captured["base_url"] == "https://api.openai.com/v1"
    assert captured["model"] == "gpt-4.1-mini"

    client.put(
        "/api/providers/ollama",
        json={"base_url": "http://127.0.0.1:11888/v1", "custom_models": ["qwen2.5:14b"]},
    )
    captured.clear()
    local_adapter = get_adapter("ollama", "qwen2.5:14b")
    local_adapter._build_client()
    assert captured["api_key"] == "ollama"
    assert captured["base_url"] == "http://127.0.0.1:11888/v1"
    assert captured["model"] == "qwen2.5:14b"
