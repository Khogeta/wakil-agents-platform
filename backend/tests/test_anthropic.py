"""اختبارات مزوّد Anthropic Claude: الكتالوج، المفتاح، الفحص، المحوّل، والأدوات والرؤية."""
from __future__ import annotations

import json
from typing import Any

import pytest

from backend.app.runtime import anthropic_adapter, provider_probe


def _provider(client, provider_id: str) -> dict[str, Any]:
    return {item["id"]: item for item in client.get("/api/providers").json()}[provider_id]


def _agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل كلود",
        "description": "وكيل اختبار لمزوّد Anthropic.",
        "instructions": "أنت وكيل عربي دقيق تستخدم الأدوات المصرّح بها للإجابة.",
        "provider": "anthropic",
        "model": "claude-sonnet-5.5",
        "tools": ["calculator"],
        "skills": [],
        "max_steps": 4,
        "max_output_tokens": 0,
        "memory_enabled": False,
        "memory_window": 0,
        "color": "rose",
        "icon": "calculator",
    }
    payload.update(overrides)
    return payload


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False) if payload is not None else ""

    def json(self) -> Any:
        return self._payload


class _FakeAsyncClient:
    calls: list[dict[str, Any]] = []
    responses: list[_FakeResponse] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.timeout = kwargs.get("timeout")

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def post(self, url: str, headers: dict[str, str] | None = None, json: Any = None) -> _FakeResponse:
        _FakeAsyncClient.calls.append({"url": url, "headers": headers, "json": json})
        return _FakeAsyncClient.responses.pop(0)


def test_anthropic_catalog_app_key_env_fallback_and_agents(client, monkeypatch):
    from backend.app.config import get_settings

    anthropic = _provider(client, "anthropic")
    assert anthropic["title_ar"] == "أنثروبيك (Claude)"
    assert anthropic["configured"] is False
    assert anthropic["requires_key"] is True
    assert anthropic["is_demo"] is False
    assert anthropic["supports_custom_models"] is True
    assert anthropic["supports_base_url"] is False
    assert anthropic["base_url"] == "https://api.anthropic.com/v1"
    assert anthropic["suggested_models"] == [
        "claude-opus-5.5",
        "claude-sonnet-5.5",
        "claude-haiku-5.5",
    ]
    assert "ANTHROPIC_API_KEY" in anthropic["key_hint_ar"]
    assert set(anthropic["output_limits"].values()) == {4096}

    secret = "sk-ant-api03-secret-key-9876"
    saved_response = client.put(
        "/api/providers/anthropic",
        json={
            "api_key": secret,
            "custom_models": ["claude-opus-5.5", "claude-future-preview"],
        },
    )
    assert saved_response.status_code == 200
    saved = saved_response.json()
    assert saved["configured"] is True
    assert saved["key_source"] == "app"
    assert saved["saved_in_app"] is True
    assert saved["key_masked"] == "••••••••9876"
    assert secret not in saved_response.text
    assert saved["custom_models"] == ["claude-opus-5.5", "claude-future-preview"]
    assert "claude-future-preview" in saved["models"]

    # تعديل النماذج المخصصة دون إرسال مفتاح جديد يحافظ على المفتاح المحفوظ.
    kept = client.put(
        "/api/providers/anthropic", json={"custom_models": ["claude-sonnet-5.5"]}
    ).json()
    assert kept["configured"] is True
    assert kept["key_masked"].endswith("9876")

    created = client.post("/api/agents", json=_agent_payload())
    assert created.status_code == 201, created.text
    assert created.json()["provider"] == "anthropic"
    assert created.json()["model"] == "claude-sonnet-5.5"
    future = client.post(
        "/api/agents",
        json=_agent_payload(name="وكيل كلود مستقبلي", model="claude-opus-9-preview"),
    )
    assert future.status_code == 201
    invalid = client.post(
        "/api/agents",
        json=_agent_payload(name="وكيل غير صالح", model="bad model name"),
    )
    assert invalid.status_code == 422
    assert "اسم النموذج" in invalid.json()["detail"]

    deleted = client.delete("/api/providers/anthropic").json()
    assert deleted["configured"] is False
    assert deleted["key_source"] is None
    assert deleted["saved_in_app"] is False
    assert deleted["custom_models"] == []

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env-fallback-5555")
    get_settings.cache_clear()
    try:
        env_state = _provider(client, "anthropic")
        assert env_state["configured"] is True
        assert env_state["key_source"] == "env"
        assert env_state["saved_in_app"] is False
        assert env_state["key_masked"] == "••••••••5555"

        app_state = client.put(
            "/api/providers/anthropic", json={"api_key": "sk-ant-app-override-6666"}
        ).json()
        assert app_state["key_source"] == "app"
        assert app_state["key_masked"].endswith("6666")

        removed = client.delete("/api/providers/anthropic").json()
        assert removed["configured"] is True
        assert removed["key_source"] == "env"
        assert removed["key_masked"].endswith("5555")
    finally:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        get_settings.cache_clear()


def test_anthropic_probe_uses_x_api_key_and_version_headers(client, monkeypatch):
    client.put("/api/providers/anthropic", json={"api_key": "sk-ant-probe-1234"})
    captured: dict[str, Any] = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _FakeResponse(
            200,
            {
                "data": [
                    {"id": "claude-opus-5.5", "display_name": "Claude Opus 5.5"},
                    {"id": "claude-sonnet-5.5"},
                ],
                "has_more": False,
            },
        )

    monkeypatch.setattr(provider_probe.httpx, "get", fake_get)
    response = client.post("/api/providers/anthropic/test")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["available_models"] == ["claude-opus-5.5", "claude-sonnet-5.5"]
    assert "الاتصال ناجح" in body["message"]
    assert captured["url"] == "https://api.anthropic.com/v1/models"
    assert captured["headers"]["x-api-key"] == "sk-ant-probe-1234"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in captured["headers"]

    monkeypatch.setattr(
        provider_probe.httpx,
        "get",
        lambda *_args, **_kwargs: _FakeResponse(
            401, {"error": {"type": "authentication_error", "message": "invalid x-api-key"}}
        ),
    )
    bad = client.post("/api/providers/anthropic/test")
    assert bad.status_code == 400
    assert "رفض مزوّد" in bad.json()["detail"]


@pytest.mark.asyncio
async def test_anthropic_adapter_tool_calling_request_and_usage(client, monkeypatch):
    key = "sk-ant-runtime-key-4321"
    client.put("/api/providers/anthropic", json={"api_key": key})
    agent = client.post("/api/agents", json=_agent_payload()).json()
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(
            200,
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5.5",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_calc_1",
                        "name": "calculator",
                        "input": {"expression": "2400 * 15 / 100"},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 1000, "output_tokens": 50},
            },
        ),
        _FakeResponse(
            200,
            {
                "id": "msg_2",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5.5",
                "content": [{"type": "text", "text": "الناتج هو 360 ريالاً."}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1500, "output_tokens": 20},
            },
        ),
    ]
    monkeypatch.setattr(anthropic_adapter.httpx, "AsyncClient", _FakeAsyncClient)

    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما قيمة خصم 15% على مبلغ 2400 ريال؟"},
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["final_output"] == "الناتج هو 360 ريالاً."
    assert run["llm_calls"] == 2
    assert run["tool_calls"] == 1
    assert run["input_tokens"] == 2500
    assert run["output_tokens"] == 70
    assert run["cost_usd"] == pytest.approx(0.00855, abs=1e-8)
    assert any(step.get("tool") == "calculator" for step in run["steps"])
    assert len(_FakeAsyncClient.calls) == 2

    first_call = _FakeAsyncClient.calls[0]
    assert first_call["url"] == "https://api.anthropic.com/v1/messages"
    assert first_call["headers"]["x-api-key"] == key
    assert first_call["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in first_call["headers"]
    first_body = first_call["json"]
    assert first_body["model"] == "claude-sonnet-5.5"
    assert first_body["max_tokens"] == 4096
    assert first_body["temperature"] == 0.2
    assert "وكيل كلود" in first_body["system"]
    assert first_body["messages"][0]["role"] == "user"
    assert first_body["messages"][0]["content"][0]["type"] == "text"
    tool_names = [tool["name"] for tool in first_body["tools"]]
    assert tool_names == ["calculator"]
    assert "input_schema" in first_body["tools"][0]
    assert "function" not in first_body["tools"][0]

    second_body = _FakeAsyncClient.calls[1]["json"]
    assistant_message = second_body["messages"][-2]
    assert assistant_message["role"] == "assistant"
    assert assistant_message["content"][0]["type"] == "tool_use"
    assert assistant_message["content"][0]["id"] == "toolu_calc_1"
    assert assistant_message["content"][0]["name"] == "calculator"
    assert assistant_message["content"][0]["input"] == {"expression": "2400 * 15 / 100"}
    tool_result_message = second_body["messages"][-1]
    assert tool_result_message["role"] == "user"
    result_block = tool_result_message["content"][0]
    assert result_block["type"] == "tool_result"
    assert result_block["tool_use_id"] == "toolu_calc_1"
    assert "360" in result_block["content"]
    assert "is_error" not in result_block


def test_anthropic_message_conversion_merges_tool_results_and_images(monkeypatch):
    monkeypatch.setattr(
        "backend.app.attachments.get_attachment_image_base64",
        lambda image_id: ("image/png", "YWJj") if image_id == "att_img" else None,
    )
    messages = [
        {"role": "system", "content": "نظام أول"},
        {"role": "system", "content": "نظام ثان"},
        {
            "role": "user",
            "content": "حلّل الصورة المرفقة",
            "images": [{"id": "att_img"}],
        },
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "toolu_a", "name": "calculator", "arguments": {"expression": "1+1"}},
                {"id": "toolu_b", "name": "database_lookup", "arguments": {"query": "select 1"}},
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "toolu_a",
            "name": "calculator",
            "content": json.dumps({"ok": False, "error": "رفض المستخدم"}, ensure_ascii=False),
        },
        {
            "role": "tool",
            "tool_call_id": "toolu_b",
            "name": "database_lookup",
            "content": json.dumps({"ok": True, "data": {"rows": []}}, ensure_ascii=False),
        },
    ]
    system, converted = anthropic_adapter.convert_messages(messages)
    assert system == "نظام أول\n\nنظام ثان"
    assert len(converted) == 3
    assert converted[0]["role"] == "user"
    assert converted[0]["content"][0] == {"type": "text", "text": "حلّل الصورة المرفقة"}
    assert converted[0]["content"][1] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": "YWJj"},
    }
    assert converted[1]["role"] == "assistant"
    assert [block["type"] for block in converted[1]["content"]] == ["tool_use", "tool_use"]
    assert converted[1]["content"][0]["id"] == "toolu_a"
    assert converted[1]["content"][1]["id"] == "toolu_b"
    # نتيجتا الأداتين تُدمجان في رسالة مستخدم واحدة كما يتطلب Anthropic.
    assert converted[2]["role"] == "user"
    assert len(converted[2]["content"]) == 2
    assert converted[2]["content"][0]["type"] == "tool_result"
    assert converted[2]["content"][0]["tool_use_id"] == "toolu_a"
    assert converted[2]["content"][0]["is_error"] is True
    assert converted[2]["content"][1]["tool_use_id"] == "toolu_b"
    assert "is_error" not in converted[2]["content"][1]

    tools = anthropic_adapter.convert_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "calculator",
                    "description": "آلة حاسبة",
                    "parameters": {
                        "type": "object",
                        "properties": {"expression": {"type": "string"}},
                        "required": ["expression"],
                    },
                },
            }
        ]
    )
    assert tools == [
        {
            "name": "calculator",
            "description": "آلة حاسبة",
            "input_schema": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        }
    ]

    # صورة مفقودة ترفض برسالة عربية واضحة مثل مزوّدات OpenAI.
    from backend.app.runtime.providers import LLMError

    with pytest.raises(LLMError) as exc_info:
        anthropic_adapter.convert_messages(
            [{"role": "user", "content": "صورة", "images": [{"id": "att_missing"}]}]
        )
    assert "تعذّر العثور" in exc_info.value.message


@pytest.mark.asyncio
async def test_anthropic_adapter_errors_limits_and_reasoning_headroom(client, monkeypatch):
    from backend.app.runtime.providers import LLMError, get_adapter
    from backend.app.runtime.token_policy import REASONING_OUTPUT_TOKEN_LIMIT, output_token_limit

    assert output_token_limit("anthropic", "claude-sonnet-5.5") == 4096
    assert output_token_limit("anthropic", "claude-sonnet-5.5", 12000) == 12000
    assert output_token_limit("anthropic", "claude-sonnet-5.5-thinking") == REASONING_OUTPUT_TOKEN_LIMIT
    adapter = get_adapter("anthropic", "claude-sonnet-5.5")
    assert isinstance(adapter, anthropic_adapter.AnthropicAdapter)

    with pytest.raises(LLMError) as no_key:
        await adapter.complete([{"role": "user", "content": "مرحباً"}], [])
    assert "غير مهيأ" in no_key.value.message
    assert "ANTHROPIC_API_KEY" in no_key.value.message

    client.put("/api/providers/anthropic", json={"api_key": "sk-ant-error-key-1234"})
    monkeypatch.setattr(anthropic_adapter.httpx, "AsyncClient", _FakeAsyncClient)

    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(
            401,
            {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}},
        )
    ]
    with pytest.raises(LLMError) as auth_error:
        await adapter.complete([{"role": "user", "content": "مرحباً"}], [])
    assert "رفض مزوّد" in auth_error.value.message
    assert "أنثروبيك" in auth_error.value.message

    _FakeAsyncClient.responses = [
        _FakeResponse(
            529,
            {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
        )
    ]
    with pytest.raises(LLMError) as overloaded:
        await adapter.complete([{"role": "user", "content": "مرحباً"}], [])
    assert "مشغول حالياً" in overloaded.value.message

    # حد رموز الإخراج المخصص لوكيل يُرسل في max_tokens، ونماذج التفكير تحصل على سقف أوسع.
    thinking = get_adapter("anthropic", "claude-sonnet-5.5-thinking")
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(
            200,
            {
                "content": [{"type": "text", "text": "تم"}],
                "stop_reason": "max_tokens",
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )
    ]
    result = await thinking.complete([{"role": "user", "content": "اختبر"}], [])
    assert _FakeAsyncClient.calls[0]["json"]["max_tokens"] == REASONING_OUTPUT_TOKEN_LIMIT
    assert result.finish_reason == "max_tokens"
    assert result.max_output_tokens == REASONING_OUTPUT_TOKEN_LIMIT
    assert result.model_used == "claude-sonnet-5.5-thinking"