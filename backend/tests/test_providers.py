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
    assert openai["supports_custom_models"] is True
    assert openai["suggested_models"] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]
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


def test_grok_env_key_aliases_are_supported(client, monkeypatch):
    from backend.app.config import get_settings

    for env_name in ("XAI_API_KEY", "GROK_API_KEY", "WAKIL_XAI_API_KEY", "WAKIL_GROK_API_KEY"):
        monkeypatch.setenv(env_name, "xai-grok-env-key-5555")
        get_settings.cache_clear()
        try:
            grok = _provider(client, "grok")
            assert grok["configured"] is True
            assert grok["key_source"] == "env"
            assert grok["key_masked"].endswith("5555")
        finally:
            monkeypatch.delenv(env_name, raising=False)
            get_settings.cache_clear()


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

    # بعد حذف النماذج المخصصة تبقى أسماء النماذج الصالحة مقبولة في الوكلاء لأن القائمة اقتراحات فقط.
    accepted = client.post(
        "/api/agents",
        json=_agent_payload(provider="ollama", model="qwen2.5:14b"),
    )
    assert accepted.status_code == 201
    assert accepted.json()["model"] == "qwen2.5:14b"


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


def test_cloud_custom_models_and_arbitrary_agent_models(client):
    created = client.put(
        "/api/providers/openai",
        json={
            "api_key": "sk-custom-model-key-1234",
            "custom_models": ["gpt-6.3-astra", "my-custom/model:preview"],
        },
    )
    assert created.status_code == 200
    data = created.json()
    assert data["configured"] is True
    assert data["key_source"] == "app"
    assert data["saved_in_app"] is True
    assert data["key_masked"].endswith("1234")
    assert data["custom_models"] == ["gpt-6.3-astra", "my-custom/model:preview"]
    assert data["suggested_models"] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]
    assert "my-custom/model:preview" in data["models"]
    assert data["output_limits"]["my-custom/model:preview"] == 4096

    # تعديل النماذج المخصصة دون إرسال مفتاح جديد يحافظ على المفتاح المحفوظ.
    updated = client.put(
        "/api/providers/openai",
        json={"custom_models": ["future-model-2027"]},
    )
    assert updated.status_code == 200
    updated_data = updated.json()
    assert updated_data["configured"] is True
    assert updated_data["key_source"] == "app"
    assert updated_data["key_masked"].endswith("1234")
    assert updated_data["custom_models"] == ["future-model-2027"]
    assert "future-model-2027" in updated_data["models"]

    cleared = client.put("/api/providers/openai", json={"custom_models": []})
    assert cleared.status_code == 200
    assert cleared.json()["configured"] is True
    assert cleared.json()["key_masked"].endswith("1234")
    assert cleared.json()["custom_models"] == []
    assert cleared.json()["models"] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"]

    bulk_models = [f"discovered-model-{index}" for index in range(20)]
    bulk = client.put("/api/providers/openai", json={"custom_models": bulk_models})
    assert bulk.status_code == 200
    assert bulk.json()["custom_models"] == bulk_models
    assert all(model in bulk.json()["models"] for model in bulk_models)
    assert client.put("/api/providers/openai", json={"custom_models": []}).status_code == 200

    for provider, model in (
        ("openai", "gpt-6.3-astra"),
        ("openai", "gpt-9-unreleased"),
        ("deepseek", "deepseek-v4-pro"),
        ("grok", "grok-5-future"),
        ("openrouter", "vendor/any-model:free"),
        ("ollama", "custom-model:q4"),
    ):
        response = client.post(
            "/api/agents",
            json=_agent_payload(name=f"وكيل {model}", provider=provider, model=model),
        )
        assert response.status_code == 201, (provider, model, response.text)
        assert response.json()["provider"] == provider
        assert response.json()["model"] == model

    invalid = client.post(
        "/api/agents",
        json=_agent_payload(provider="openai", model="bad model name"),
    )
    assert invalid.status_code == 422
    assert "اسم النموذج" in invalid.json()["detail"]

    invalid_custom = client.put(
        "/api/providers/openai",
        json={"custom_models": ["bad model name"]},
    )
    assert invalid_custom.status_code == 422
    assert "اسم النموذج" in invalid_custom.json()["detail"]

    deleted = client.delete("/api/providers/openai").json()
    assert deleted["configured"] is False
    assert deleted["custom_models"] == []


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
        return _FakeResponse(
            200,
            {"data": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}]},
        )

    monkeypatch.setattr(provider_probe.httpx, "get", fake_get)
    ok = client.post("/api/providers/openai/test")
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True
    assert "الاتصال ناجح" in body["message"]
    assert body["available_models"] == ["gpt-6.3-astra", "gpt-6.2-sol"]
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


def test_token_policy_limits_models_and_reasoning_headroom():
    from backend.app.runtime.token_policy import (
        DEFAULT_OUTPUT_TOKEN_LIMIT,
        LOCAL_OUTPUT_TOKEN_LIMIT,
        REASONING_OUTPUT_TOKEN_LIMIT,
        generation_limit_params,
        is_reasoning_model,
        output_token_limit,
    )

    assert output_token_limit("openai", "gpt-4.1-mini") == DEFAULT_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("openrouter", "openai/gpt-4.1-mini") == DEFAULT_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("deepseek", "deepseek-chat") == DEFAULT_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("deepseek", "deepseek-reasoner") == REASONING_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("ollama", "llama3.2") == LOCAL_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("demo", "demo-agent") == 0
    assert output_token_limit("openrouter", "openai/gpt-4.1-mini", 12000) == 12000
    assert output_token_limit("deepseek", "deepseek-reasoner", 20000) == 20000
    assert output_token_limit("demo", "demo-agent", 12000) == 0

    assert output_token_limit("deepseek", "deepseek-flash") == REASONING_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("deepseek", "deepseek-v4-pro") == REASONING_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("openai", "gpt-6.3-astra") == DEFAULT_OUTPUT_TOKEN_LIMIT
    assert output_token_limit("openai", "any-future-model") == DEFAULT_OUTPUT_TOKEN_LIMIT
    assert is_reasoning_model("deepseek-reasoner")
    assert is_reasoning_model("openai/o3-mini")
    assert is_reasoning_model("deepseek/deepseek-r1")
    assert is_reasoning_model("anthropic/claude-3.7-sonnet:thinking")
    assert not is_reasoning_model("openai/gpt-4.1-mini")
    assert not is_reasoning_model("llama-3.3-70b-versatile")

    assert generation_limit_params("openai", "gpt-4.1-mini") == (
        DEFAULT_OUTPUT_TOKEN_LIMIT,
        {"max_tokens": DEFAULT_OUTPUT_TOKEN_LIMIT},
    )
    assert generation_limit_params("grok", "grok-4.7") == (
        DEFAULT_OUTPUT_TOKEN_LIMIT,
        {"max_tokens": DEFAULT_OUTPUT_TOKEN_LIMIT},
    )
    assert generation_limit_params("openrouter", "openai/gpt-4.1-mini") == (
        DEFAULT_OUTPUT_TOKEN_LIMIT,
        {"extra_body": {"max_tokens": DEFAULT_OUTPUT_TOKEN_LIMIT}},
    )
    assert generation_limit_params("deepseek", "deepseek-reasoner") == (
        REASONING_OUTPUT_TOKEN_LIMIT,
        {"extra_body": {"max_tokens": REASONING_OUTPUT_TOKEN_LIMIT}},
    )
    assert generation_limit_params("ollama", "llama3.2") == (
        LOCAL_OUTPUT_TOKEN_LIMIT,
        {"extra_body": {"max_tokens": LOCAL_OUTPUT_TOKEN_LIMIT}},
    )
    assert generation_limit_params("openai", "gpt-4.1-mini", 16000) == (
        16000,
        {"max_tokens": 16000},
    )
    assert generation_limit_params("openrouter", "openai/gpt-4.1-mini", 12000) == (
        12000,
        {"extra_body": {"max_tokens": 12000}},
    )
    assert generation_limit_params("demo", "demo-agent", 12000) == (0, {})
    assert generation_limit_params("demo", "demo-agent") == (0, {})


def test_provider_catalog_exposes_output_limits_per_model(client):
    providers = {item["id"]: item for item in client.get("/api/providers").json()}
    assert providers["openai"]["output_limits"] == {
        "gpt-6.3-astra": 4096,
        "gpt-6.2-sol": 4096,
        "gpt-6-luna": 4096,
    }
    assert providers["deepseek"]["output_limits"]["deepseek-flash"] == 8192
    assert providers["deepseek"]["output_limits"]["deepseek-v4-pro"] == 8192
    assert providers["openrouter"]["output_limits"]["openai/gpt-6.3-astra"] == 4096
    assert providers["ollama"]["output_limits"]["llama3.2"] == 4096
    assert providers["demo"]["output_limits"] == {"demo-agent": 0}

    client.put(
        "/api/providers/ollama",
        json={"base_url": "http://localhost:1234/v1", "custom_models": ["google/gemma-3-4b"]},
    )
    updated = _provider(client, "ollama")
    assert updated["output_limits"]["google/gemma-3-4b"] == 4096


def test_adapter_applies_provider_output_caps(client, monkeypatch):
    captured: list[dict] = []

    class FakeChatOpenAI:
        def __init__(self, **kwargs) -> None:
            captured.append(kwargs)

    monkeypatch.setattr(openai_adapter, "ChatOpenAI", FakeChatOpenAI)
    from backend.app.runtime.providers import get_adapter

    for provider_id in ("openai", "deepseek", "grok", "openrouter"):
        client.put(f"/api/providers/{provider_id}", json={"api_key": "sk-test-token-cap-1234"})

    get_adapter("openai", "gpt-4.1-mini")._build_client()
    assert captured[-1]["max_tokens"] == 4096
    assert "extra_body" not in captured[-1]

    get_adapter("grok", "grok-4.7")._build_client()
    assert captured[-1]["max_tokens"] == 4096
    assert "extra_body" not in captured[-1]

    get_adapter("deepseek", "deepseek-chat")._build_client()
    assert captured[-1]["extra_body"] == {"max_tokens": 4096}
    assert "max_tokens" not in captured[-1]

    get_adapter("deepseek", "deepseek-reasoner")._build_client()
    assert captured[-1]["extra_body"] == {"max_tokens": 8192}

    get_adapter("openrouter", "openai/gpt-4.1-mini")._build_client()
    assert captured[-1]["extra_body"] == {"max_tokens": 4096}
    assert "max_tokens" not in captured[-1]

    get_adapter("ollama", "llama3.2")._build_client()
    assert captured[-1]["extra_body"] == {"max_tokens": 4096}

    get_adapter("openai", "gpt-4.1-mini", max_output_tokens=16000)._build_client()
    assert captured[-1]["max_tokens"] == 16000
    get_adapter("openrouter", "openai/gpt-4.1-mini", max_output_tokens=12000)._build_client()
    assert captured[-1]["extra_body"] == {"max_tokens": 12000}


def test_cloud_run_trace_records_output_token_cap(client, monkeypatch):
    from backend.app.runtime import graph
    from backend.app.runtime.providers import LLMResponse

    client.put("/api/providers/openai", json={"api_key": "sk-test-trace-cap-1234"})

    captured_limits: list[int] = []

    class FakeAdapter:
        async def complete(self, messages, tools):
            return LLMResponse(
                content="إجابة تجريبية قصيرة.",
                input_tokens=12,
                output_tokens=6,
                model_used="gpt-4.1-mini",
            )

    def fake_adapter(provider, model, max_output_tokens=0):
        captured_limits.append(max_output_tokens)
        return FakeAdapter()

    monkeypatch.setattr(graph, "get_adapter", fake_adapter)
    agent = client.post(
        "/api/agents",
        json=_agent_payload(
            name="وكيل اختبار السقف",
            provider="openai",
            model="gpt-4.1-mini",
            tools=[],
        ),
    ).json()
    run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أجب باختصار عن أهمية تنظيم البيانات."},
    ).json()
    assert run["status"] == "completed"
    llm_step = next(step for step in run["steps"] if step["type"] == "llm")
    assert llm_step["meta"]["max_output_tokens"] == 4096
    assert run["input_tokens"] == 12
    assert run["output_tokens"] == 6
    assert run["output_truncated"] is False
    assert captured_limits == [0]

    client.patch(f"/api/agents/{agent['id']}", json={"max_output_tokens": 12000})
    custom_run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أعد تقريراً أطول عن تنظيم البيانات."},
    ).json()
    custom_step = next(step for step in custom_run["steps"] if step["type"] == "llm")
    assert custom_step["meta"]["max_output_tokens"] == 12000
    assert captured_limits[-1] == 12000


def test_truncated_final_output_is_flagged_in_run_and_trace(client, monkeypatch):
    from backend.app.runtime import graph
    from backend.app.runtime.providers import LLMResponse

    class FakeAdapter:
        async def complete(self, messages, tools):
            return LLMResponse(
                content="إجابة طويلة توقفت عند الحد.",
                input_tokens=50,
                output_tokens=4096,
                model_used="gpt-4.1-mini",
                finish_reason="length",
                max_output_tokens=4096,
            )

    monkeypatch.setattr(graph, "get_adapter", lambda provider, model, limit=0: FakeAdapter())
    client.put("/api/providers/openai", json={"api_key": "sk-test-truncated-1234"})
    agent = client.post(
        "/api/agents",
        json=_agent_payload(
            name="وكيل اختبار الاقتطاع",
            provider="openai",
            model="gpt-4.1-mini",
            tools=[],
        ),
    ).json()
    run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "اكتب تقريراً مفصلاً."},
    ).json()
    assert run["status"] == "completed"
    assert run["output_truncated"] is True
    llm_step = next(step for step in run["steps"] if step["type"] == "llm")
    assert llm_step["meta"]["truncated"] is True
    assert llm_step["meta"]["finish_reason"] == "length"
    assert "سقف رموز الإخراج" in llm_step["detail"]
    fetched = client.get(f"/api/runs/{run['id']}").json()
    assert fetched["output_truncated"] is True


def test_empty_truncated_reasoning_response_fails_with_clear_guidance(client, monkeypatch):
    from backend.app.runtime import graph
    from backend.app.runtime.providers import LLMResponse

    class FakeAdapter:
        async def complete(self, messages, tools):
            return LLMResponse(
                content="",
                input_tokens=50,
                output_tokens=4096,
                model_used="gpt-4.1-mini",
                finish_reason="length",
                max_output_tokens=4096,
            )

    monkeypatch.setattr(graph, "get_adapter", lambda provider, model, limit=0: FakeAdapter())
    client.put("/api/providers/openai", json={"api_key": "sk-test-empty-truncated-1234"})
    agent = client.post(
        "/api/agents",
        json=_agent_payload(
            name="وكيل استدلال مختصر",
            provider="openai",
            model="gpt-4.1-mini",
            tools=[],
        ),
    ).json()
    run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "فكّر ملياً ثم أجب."},
    ).json()
    assert run["status"] == "failed"
    assert "سقف رموز الإخراج" in run["error"]
    assert "ارفع" in run["error"]
    error_step = next(step for step in run["steps"] if step["type"] == "error")
    assert error_step["meta"]["truncated"] is True
    assert run["output_truncated"] is True


def test_adapter_retries_with_affordable_cap_when_provider_rejects_reservation(client, monkeypatch):
    import asyncio

    client.put("/api/providers/openrouter", json={"api_key": "sk-test-openrouter-402-1234"})
    captured: list[dict] = []
    attempts = {"count": 0}

    class FakeResponse:
        content = "تم"
        tool_calls = []
        usage_metadata = {"input_tokens": 5, "output_tokens": 3}
        response_metadata = {"finish_reason": "stop"}

    class FakeChatOpenAI:
        def __init__(self, **kwargs) -> None:
            captured.append(kwargs)

        async def ainvoke(self, messages):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError(
                    "Error code: 402 - This request requires more credits, or fewer max_tokens. "
                    "You requested up to 16384 tokens, but can only afford 4096."
                )
            return FakeResponse()

    monkeypatch.setattr(openai_adapter, "ChatOpenAI", FakeChatOpenAI)
    from backend.app.runtime.providers import get_adapter

    adapter = get_adapter("openrouter", "openai/gpt-4.1-mini", max_output_tokens=16384)
    response = asyncio.run(adapter.complete([{"role": "user", "content": "مرحباً"}], []))
    assert attempts["count"] == 2
    assert captured[0]["extra_body"] == {"max_tokens": 16384}
    assert captured[1]["extra_body"] == {"max_tokens": 4096}
    assert response.content == "تم"
    assert response.finish_reason == "stop"
    assert response.cap_adjusted is True
    assert response.max_output_tokens == 4096


def test_local_provider_uses_long_timeout_without_retry(client, monkeypatch):
    from backend.app.config import get_settings

    captured: list[dict] = []

    class FakeChatOpenAI:
        def __init__(self, **kwargs) -> None:
            captured.append(kwargs)

    monkeypatch.setattr(openai_adapter, "ChatOpenAI", FakeChatOpenAI)
    from backend.app.runtime.providers import get_adapter

    client.put("/api/providers/openai", json={"api_key": "sk-test-timeout-1234"})

    get_adapter("openai", "gpt-4.1-mini")._build_client()
    assert captured[-1]["timeout"] == 120
    assert captured[-1]["max_retries"] == 1

    get_adapter("ollama", "qwen/qwen3.5-9b")._build_client()
    assert captured[-1]["timeout"] == 900
    assert captured[-1]["max_retries"] == 0

    monkeypatch.setenv("WAKIL_LLM_TIMEOUT_SECONDS", "300")
    monkeypatch.setenv("WAKIL_LOCAL_LLM_TIMEOUT_SECONDS", "1800")
    get_settings.cache_clear()
    captured.clear()

    get_adapter("openai", "gpt-4.1-mini")._build_client()
    assert captured[-1]["timeout"] == 300
    assert captured[-1]["max_retries"] == 1

    get_adapter("ollama", "qwen/qwen3.5-9b")._build_client()
    assert captured[-1]["timeout"] == 1800
    assert captured[-1]["max_retries"] == 0

    local_error = openai_adapter._friendly_error(
        RuntimeError("Request timed out."),
        "محلي (Ollama / LM Studio)",
        timeout_seconds=1800,
        is_local=True,
    )
    assert "1800" in local_error.message
    assert "WAKIL_LOCAL_LLM_TIMEOUT_SECONDS" in local_error.message

    cloud_error = openai_adapter._friendly_error(
        RuntimeError("Request timed out."),
        "أوبن إيه آي (OpenAI)",
        timeout_seconds=300,
    )
    assert "انتهت مهلة الاتصال" in cloud_error.message
    assert "WAKIL_LOCAL_LLM_TIMEOUT_SECONDS" not in cloud_error.message


def test_credit_error_mentions_automatic_output_cap():
    error = openai_adapter._friendly_error(
        RuntimeError(
            "Error code: 402 - This request requires more credits, or fewer max_tokens. "
            "You requested up to 4096 tokens, but can only afford 500."
        ),
        "أوبن روتر (OpenRouter)",
    )
    assert "لا يغطي هذا الطلب" in error.message
    assert "رصيد" in error.message
    assert "سقف رموز الإخراج" in error.message
    assert "أوبن روتر" in error.message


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
