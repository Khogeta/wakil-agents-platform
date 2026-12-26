"""اختبارات المرحلة الثالثة: تكاملات MCP و REST والموافقة البشرية على الأدوات الحساسة."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from backend.app.integrations import clients
from backend.app.integrations.clients import (
    IntegrationError,
    _build_rest_url,
    _parse_sse_messages,
    normalize_mcp_tool_result,
    secret_mask,
    validate_arguments,
    validate_endpoint_url,
    validate_headers,
    validate_input_schema,
    validate_tool_name,
)
from backend.app.tools import ToolInputError

REST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "customer": {"type": "string", "minLength": 2},
        "amount": {"type": "number", "minimum": 1},
    },
    "required": ["customer", "amount"],
}


def rest_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "خدمة الفوترة",
        "description": "تكامل تجريبي لإنشاء الدفعات المالية.",
        "kind": "rest",
        "endpoint": "https://api.example.com/customers/{customer}/charges",
        "auth_type": "bearer",
        "auth_secret": "sk-rest-secret-1234",
        "rest_method": "POST",
        "tool_name": "create_charge",
        "tool_description": "ينشئ دفعة مالية جديدة لعميل محدد لدى خدمة الفوترة.",
        "input_schema": REST_SCHEMA,
        "approval_required": True,
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def mcp_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "خادم إدارة العملاء",
        "description": "خادم MCP تجريبي للبحث في العملاء.",
        "kind": "mcp",
        "endpoint": "https://mcp.example.com/mcp",
        "auth_type": "header",
        "auth_header": "X-API-Key",
        "auth_secret": "mcp-secret-9876",
        "approval_required": True,
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def make_agent(client, *, name: str, tools: list[str], **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "description": "وكيل اختبار تكاملات خارجية.",
        "instructions": "أنت وكيل اختبار عربي دقيق. استخدم الأدوات المصرّح بها فقط ولا تختلق النتائج.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": tools,
        "max_steps": 6,
        "max_output_tokens": 0,
        "memory_enabled": False,
        "memory_window": 0,
        "color": "teal",
        "icon": "briefcase",
    }
    payload.update(overrides)
    response = client.post("/api/agents", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


class ScriptedAdapter:
    """محوّل نموذج وهمي: يستدعي أداة في الجولة الأولى ثم يصوغ إجابة نهائية."""

    def __init__(self, tool_name: str, arguments: dict[str, Any], final_text: str) -> None:
        self.tool_name = tool_name
        self.arguments = arguments
        self.final_text = final_text
        self.calls: list[dict[str, Any]] = []

    async def complete(self, messages, tools):
        from backend.app.runtime.providers import LLMResponse, ToolCall

        self.calls.append({"messages": copy.deepcopy(messages), "tools": copy.deepcopy(tools)})
        if len(self.calls) == 1:
            return LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(id="call_1", name=self.tool_name, arguments=self.arguments)
                ],
                input_tokens=20,
                output_tokens=10,
            )
        return LLMResponse(
            content=self.final_text,
            input_tokens=30,
            output_tokens=15,
        )


def install_adapter(monkeypatch, adapter: ScriptedAdapter) -> None:
    from backend.app.runtime import graph

    monkeypatch.setattr(graph, "get_adapter", lambda provider, model, limit=0: adapter)


# ------------------------------ التحقق من العملاء ------------------------------


def test_endpoint_headers_and_tool_name_validation():
    assert validate_endpoint_url(" https://api.example.com/v1/items ") == "https://api.example.com/v1/items"
    for bad in (
        "",
        "ftp://example.com/x",
        "https://user:pass@example.com/x",
        "https://example.com/x?token=1",
        "https://example.com/x#frag",
        "https://example.com/white space",
    ):
        with pytest.raises(IntegrationError):
            validate_endpoint_url(bad)

    assert validate_headers({"X-Tenant": "acme"}) == {"X-Tenant": "acme"}
    for bad_headers in (
        {"Host": "evil.example"},
        {"Mcp-Session-Id": "abc"},
        {"Content-Type": "text/plain"},
        {"X-Test": "line1\r\nline2"},
        {"Bad Header": "x"},
    ):
        with pytest.raises(IntegrationError):
            validate_headers(bad_headers)

    assert validate_tool_name("create_charge") == "create_charge"
    for bad_name in ("", "has space", "9?bad", "اسم-عربي"):
        with pytest.raises(IntegrationError):
            validate_tool_name(bad_name)


def test_input_schema_and_argument_validation():
    schema = validate_input_schema(REST_SCHEMA)
    assert schema["type"] == "object"
    assert validate_arguments(schema, {"customer": "عميل", "amount": 50}) == {
        "customer": "عميل",
        "amount": 50,
    }
    with pytest.raises(ToolInputError) as missing:
        validate_arguments(schema, {"customer": "عميل"})
    assert "amount" in missing.value.message
    with pytest.raises(ToolInputError):
        validate_arguments(schema, {"customer": "ع", "amount": 50})
    with pytest.raises(ToolInputError):
        validate_arguments(schema, {"customer": "عميل", "amount": "50"})
    with pytest.raises(ToolInputError):
        validate_arguments(schema, {"customer": "عميل", "amount": 0})
    with pytest.raises(ToolInputError):
        validate_arguments(schema, "not-an-object")  # type: ignore[arg-type]

    enum_schema = {
        "type": "object",
        "properties": {"status": {"type": "string", "enum": ["open", "closed"]}},
        "additionalProperties": False,
    }
    assert validate_arguments(enum_schema, {"status": "open"}) == {"status": "open"}
    with pytest.raises(ToolInputError):
        validate_arguments(enum_schema, {"status": "pending"})
    with pytest.raises(ToolInputError):
        validate_arguments(enum_schema, {"extra": True})

    with pytest.raises(IntegrationError):
        validate_input_schema({"type": "string", "properties": {}})
    with pytest.raises(IntegrationError):
        validate_input_schema({"type": "object", "properties": {}, "required": ["missing"]})


def test_rest_url_building_mcp_sse_and_masking():
    url, remaining = _build_rest_url(
        "https://api.example.com/customers/{customer}/charges/{amount}",
        {"customer": "عميل / تجريبي", "amount": 120, "currency": "SAR"},
    )
    assert "customers/%D8%B9%D9%85%D9%8A%D9%84%20%2F%20%D8%AA%D8%AC%D8%B1%D9%8A%D8%A8%D9%8A/" in url
    assert url.endswith("/charges/120")
    assert remaining == {"currency": "SAR"}

    messages = _parse_sse_messages(
        'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
        "data: [DONE]\n\n"
    )
    assert messages == [{"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}]

    result = normalize_mcp_tool_result({"content": [{"type": "text", "text": '{"value": 7}'}]})
    assert result["value"] == 7
    joined = normalize_mcp_tool_result(
        {"content": [{"type": "text", "text": "سطر أول"}, {"type": "text", "text": "سطر ثانٍ"}]}
    )
    assert "سطر أول" in joined["text"] and "سطر ثانٍ" in joined["text"]
    with pytest.raises(IntegrationError):
        normalize_mcp_tool_result({"isError": True, "content": [{"type": "text", "text": "boom"}]})
    assert secret_mask("sk-rest-secret-1234") == "••••1234"
    assert secret_mask("abcd") == "••••"
    assert secret_mask(None) == ""


# ------------------------------ إدارة التكاملات ------------------------------


def test_rest_integration_crud_masks_secret_and_registers_tool(client):
    created_resp = client.post("/api/integrations", json=rest_payload())
    assert created_resp.status_code == 201, created_resp.text
    created = created_resp.json()
    assert created["kind"] == "rest"
    assert created["name"] == "خدمة الفوترة"
    assert created["has_auth_secret"] is True
    assert created["auth_secret_masked"] == "••••1234"
    assert "auth_secret" not in created
    assert created["tools_count"] == 1
    assert created["tools"][0]["name"] == "create_charge"
    assert created["tools"][0]["slug"] == "create_charge"
    runtime_name = created["tools"][0]["runtime_name"]
    assert runtime_name == f"ext_{created['id']}_create_charge"
    assert created["tools"][0]["requires_approval"] is True

    listed = client.get("/api/integrations").json()
    assert len(listed) == 1
    assert listed[0]["id"] == created["id"]
    assert "auth_secret" not in listed[0]

    test_resp = client.post(f"/api/integrations/{created['id']}/test")
    assert test_resp.status_code == 200
    test_data = test_resp.json()
    assert test_data["ok"] is True
    assert test_data["tools_count"] == 1
    assert client.get(f"/api/integrations/{created['id']}").json()["last_status"] == "connected"

    catalog = {tool["name"]: tool for tool in client.get("/api/tools").json()}
    assert runtime_name in catalog
    tool = catalog[runtime_name]
    assert tool["source"] == "rest"
    assert tool["integration_id"] == created["id"]
    assert tool["integration_name"] == "خدمة الفوترة"
    assert tool["requires_approval"] is True
    assert tool["parameters"]["required"] == ["customer", "amount"]
    # الأدوات الأصلية تبقى موجودة
    assert {"calculator", "database_lookup", "file_reader"} <= set(catalog)

    # تعديل الاسم دون إرسال سر جديد يحافظ على السر المحفوظ
    patched = client.patch(
        f"/api/integrations/{created['id']}",
        json={"name": "خدمة الفوترة المحدثة", "description": "وصف محدث."},
    )
    assert patched.status_code == 200
    patched_data = patched.json()
    assert patched_data["name"] == "خدمة الفوترة المحدثة"
    assert patched_data["has_auth_secret"] is True
    assert patched_data["auth_secret_masked"] == "••••1234"
    assert "auth_secret" not in patched_data

    # تغيير طريقة المصادقة يتطلب سراً جديداً ولا يعيد استخدام السر القديم
    switched_without_secret = client.patch(
        f"/api/integrations/{created['id']}",
        json={"auth_type": "header", "auth_header": "X-API-Key"},
    )
    assert switched_without_secret.status_code == 422
    assert "قيمة ترويسة المصادقة" in switched_without_secret.json()["detail"]
    switched = client.patch(
        f"/api/integrations/{created['id']}",
        json={
            "auth_type": "header",
            "auth_header": "X-API-Key",
            "auth_secret": "header-secret-5678",
        },
    )
    assert switched.status_code == 200
    assert switched.json()["auth_type"] == "header"
    assert switched.json()["auth_secret_masked"] == "••••5678"

    # السر الجديد يتقدّم على طلب المسح عند إرسالهما معاً
    replaced = client.patch(
        f"/api/integrations/{created['id']}",
        json={"auth_secret": "replacement-secret-9012", "clear_auth_secret": True},
    )
    assert replaced.status_code == 200
    assert replaced.json()["auth_secret_masked"] == "••••9012"

    # العودة إلى «دون مصادقة» تمسح السر المحفوظ
    without_auth = client.patch(
        f"/api/integrations/{created['id']}", json={"auth_type": "none"}
    )
    assert without_auth.status_code == 200
    assert without_auth.json()["has_auth_secret"] is False
    assert without_auth.json()["auth_secret_masked"] == ""

    # تعطيل التكامل يزيل أدواته من الكتالوج
    disabled = client.patch(f"/api/integrations/{created['id']}", json={"enabled": False}).json()
    assert disabled["enabled"] is False
    assert runtime_name not in {tool["name"] for tool in client.get("/api/tools").json()}

    # حذف التكامل
    deleted = client.delete(f"/api/integrations/{created['id']}")
    assert deleted.status_code == 200
    assert "تم حذف التكامل" in deleted.json()["message"]
    assert client.get(f"/api/integrations/{created['id']}").status_code == 404
    assert client.post(f"/api/integrations/{created['id']}/test").status_code == 404
    assert client.delete(f"/api/integrations/{created['id']}").status_code == 404


def test_integration_validation_errors_are_arabic(client):
    bad_endpoint = client.post(
        "/api/integrations", json=rest_payload(endpoint="https://user:pass@example.com/x")
    )
    assert bad_endpoint.status_code == 422
    assert "عنوان الخدمة غير صالح" in bad_endpoint.json()["detail"]

    missing_secret = client.post(
        "/api/integrations", json=rest_payload(auth_type="bearer", auth_secret=None)
    )
    assert missing_secret.status_code == 422
    assert "رمز المصادقة" in missing_secret.json()["detail"]

    bad_header = client.post(
        "/api/integrations", json=rest_payload(headers={"Host": "evil.example"})
    )
    assert bad_header.status_code == 422
    assert "محجوزة" in bad_header.json()["detail"]

    bad_rest = client.post(
        "/api/integrations", json=rest_payload(input_schema={"type": "object", "properties": {}, "required": ["id"]})
    )
    assert bad_rest.status_code == 422
    assert "غير معرفة" in bad_rest.json()["detail"]

    bad_tool = client.post("/api/integrations", json=rest_payload(tool_name="has space"))
    assert bad_tool.status_code == 422
    assert "اسم أداة REST" in bad_tool.json()["detail"]

    assert client.patch("/api/integrations/int_missing", json={"name": "اسم جديد"}).status_code == 404
    assert client.post("/api/integrations/int_missing/test").status_code == 404


def test_mcp_integration_discovery_registers_tools_and_validates_agent(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=mcp_payload()).json()
    assert created["kind"] == "mcp"
    assert created["tools_count"] == 0
    assert created["last_status"] == "untested"
    integration_id = created["id"]

    discovered: list[dict[str, Any]] = [
        {
            "name": "crm.search",
            "description": "البحث عن عميل بالاسم أو البريد.",
            "parameters": {
                "type": "object",
                "properties": {"q": {"type": "string", "minLength": 1}},
                "required": ["q"],
            },
        },
        {
            "name": "crm.create_note",
            "description": "إضافة ملاحظة إلى ملف العميل.",
            "parameters": {
                "type": "object",
                "properties": {"customer_id": {"type": "string"}, "note": {"type": "string"}},
                "required": ["customer_id", "note"],
            },
        },
    ]
    seen: list[str] = []

    def fake_discover(integration):
        seen.append(integration.id)
        assert integration.auth_secret == "mcp-secret-9876"
        assert integration.auth_header == "X-API-Key"
        return discovered

    monkeypatch.setattr(service, "discover_mcp_tools", fake_discover)
    test_resp = client.post(f"/api/integrations/{integration_id}/test")
    assert test_resp.status_code == 200
    result = test_resp.json()
    assert result["ok"] is True
    assert result["tools_count"] == 2
    assert "اكتشاف 2" in result["message"]
    assert seen == [integration_id]

    stored = client.get(f"/api/integrations/{integration_id}").json()
    assert stored["last_status"] == "connected"
    assert stored["last_tested_at"] is not None
    assert [tool["name"] for tool in stored["tools"]] == ["crm.search", "crm.create_note"]
    slugs = [tool["slug"] for tool in stored["tools"]]
    assert slugs == ["crm_search", "crm_create_note"]
    runtime_search = stored["tools"][0]["runtime_name"]
    runtime_note = stored["tools"][1]["runtime_name"]
    assert runtime_search == f"ext_{integration_id}_crm_search"
    assert runtime_note == f"ext_{integration_id}_crm_create_note"

    catalog = {tool["name"]: tool for tool in client.get("/api/tools").json()}
    assert catalog[runtime_search]["source"] == "mcp"
    assert catalog[runtime_search]["category_ar"] == "أداة خارجية عبر MCP"
    assert catalog[runtime_search]["risk_ar"].startswith("عالٍ")
    assert "auth_secret" not in stored

    agent = make_agent(client, name="وكيل العملاء الخارجي", tools=[runtime_search, "calculator"])
    assert set(agent["tools"]) == {runtime_search, "calculator"}

    unknown = client.post(
        "/api/agents",
        json={
            "name": "وكيل أداة مجهولة",
            "description": "اختبار",
            "instructions": "تعليمات كافية لاختبار رفض الأداة غير المسجلة في المنصة.",
            "provider": "demo",
            "model": "demo-agent",
            "tools": ["ext_fake_missing"],
            "skills": [],
            "max_steps": 6,
            "max_output_tokens": 0,
            "memory_enabled": False,
            "memory_window": 0,
            "color": "teal",
            "icon": "bot",
        },
    )
    assert unknown.status_code == 422
    assert "ext_fake_missing" in unknown.json()["detail"]

    # حذف التكامل يزيل أدواته من قوائم الوكلاء
    client.delete(f"/api/integrations/{integration_id}")
    refreshed = client.get(f"/api/agents/{agent['id']}").json()
    assert refreshed["tools"] == ["calculator"]


def test_mcp_probe_failure_is_reported_and_persisted(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=mcp_payload()).json()

    def failing_discover(integration):
        raise IntegrationError("رفض خادم MCP بيانات المصادقة. تحقق من المفتاح أو الترويسة.")

    monkeypatch.setattr(service, "discover_mcp_tools", failing_discover)
    result = client.post(f"/api/integrations/{created['id']}/test").json()
    assert result["ok"] is False
    assert result["tools_count"] == 0
    assert "بيانات المصادقة" in result["message"]
    stored = client.get(f"/api/integrations/{created['id']}").json()
    assert stored["last_status"] == "error"
    assert "بيانات المصادقة" in stored["last_error"]


# ------------------------------ تنفيذ الأدوات الخارجية ------------------------------


def test_rest_tool_without_approval_executes_directly(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post(
        "/api/integrations", json=rest_payload(approval_required=False)
    ).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل فوترة مباشر", tools=[runtime_name])

    executed: list[dict[str, Any]] = []

    def fake_rest(integration, arguments):
        executed.append({"id": integration.id, "arguments": arguments})
        return {
            "status": 201,
            "method": "POST",
            "data": {"id": "ch_1", "customer": arguments["customer"], "amount": arguments["amount"]},
        }

    monkeypatch.setattr(service, "call_rest_tool", fake_rest)
    adapter = ScriptedAdapter(runtime_name, {"customer": "شركة النور", "amount": 120}, "تم إنشاء الدفعة ch_1.")
    install_adapter(monkeypatch, adapter)

    response = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "أنشئ دفعة مالية للعميل شركة النور بمبلغ 120."}
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["error"] is None
    assert run["pending_approval"] is None
    assert run["tool_calls"] == 1
    assert run["llm_calls"] == 2
    assert run["final_output"] == "تم إنشاء الدفعة ch_1."
    assert executed == [
        {"id": created["id"], "arguments": {"customer": "شركة النور", "amount": 120}}
    ]

    assert [step["type"] for step in run["steps"]] == ["llm", "tool", "llm", "final"]
    tool_step = run["steps"][1]
    assert tool_step["tool"] == runtime_name
    assert tool_step["status"] == "success"
    assert tool_step["meta"]["integration_id"] == created["id"]
    assert tool_step["meta"]["integration_kind"] == "rest"
    assert tool_step["meta"]["approval"] == "not_required"
    assert "ch_1" in tool_step["output_preview"]

    # النموذج استلم مخطط الأداة الخارجية ورسالة نتيجة الأداة
    assert runtime_name in {
        item["function"]["name"] for item in adapter.calls[0]["tools"]
    }
    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert tool_message["tool_call_id"] == "call_1"
    assert '"ok": true' in tool_message["content"]
    assert "ch_1" in tool_message["content"]


def test_mcp_tool_without_approval_executes_via_mcp_client(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=mcp_payload(approval_required=False)).json()
    monkeypatch.setattr(
        service,
        "discover_mcp_tools",
        lambda integration: [
            {
                "name": "crm.search",
                "description": "البحث عن عميل.",
                "parameters": {
                    "type": "object",
                    "properties": {"q": {"type": "string"}},
                    "required": ["q"],
                },
            }
        ],
    )
    tested = client.post(f"/api/integrations/{created['id']}/test").json()
    assert tested["ok"] is True
    stored = client.get(f"/api/integrations/{created['id']}").json()
    runtime_name = stored["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل بحث العملاء", tools=[runtime_name])

    mcp_calls: list[dict[str, Any]] = []

    def fake_mcp(integration, original_name, arguments):
        mcp_calls.append(
            {
                "integration_id": integration.id,
                "name": original_name,
                "arguments": arguments,
            }
        )
        return {"found": 1, "customers": [{"name": "شركة الأمل"}]}

    monkeypatch.setattr(service, "call_mcp_tool", fake_mcp)
    adapter = ScriptedAdapter(runtime_name, {"q": "الأمل"}, "وُجد عميل واحد: شركة الأمل.")
    install_adapter(monkeypatch, adapter)

    run = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "ابحث عن عميل باسم الأمل."}
    ).json()
    assert run["status"] == "completed"
    assert mcp_calls == [
        {"integration_id": created["id"], "name": "crm.search", "arguments": {"q": "الأمل"}}
    ]
    tool_step = next(step for step in run["steps"] if step["type"] == "tool")
    assert tool_step["tool"] == runtime_name
    assert tool_step["meta"]["integration_kind"] == "mcp"
    assert tool_step["meta"]["approval"] == "not_required"
    assert "شركة الأمل" in tool_step["output_preview"]


def test_external_tool_argument_validation_error_is_returned_to_model(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=False)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل تحقق المدخلات", tools=[runtime_name])

    called: list[Any] = []
    monkeypatch.setattr(service, "call_rest_tool", lambda integration, args: called.append(args) or {})
    adapter = ScriptedAdapter(runtime_name, {"customer": "ع", "amount": 10}, "تعذّر إنشاء الدفعة لنقص البيانات.")
    install_adapter(monkeypatch, adapter)

    run = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "أنشئ دفعة بالبيانات الناقصة."}
    ).json()
    assert run["status"] == "completed"
    assert called == []
    tool_step = next(step for step in run["steps"] if step["type"] == "tool")
    assert tool_step["status"] == "error"
    assert "customer" in tool_step["detail"]
    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert '"ok": false' in tool_message["content"]


# ------------------------------ الموافقة البشرية ------------------------------


def test_sensitive_rest_tool_pauses_then_approves_and_resumes_same_run(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=True)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل إنشاء الدفعات", tools=[runtime_name])

    executed: list[dict[str, Any]] = []

    def fake_rest(integration, arguments):
        executed.append({"integration_id": integration.id, "arguments": arguments})
        return {"status": 201, "method": "POST", "data": {"id": "ch_approved", "amount": arguments["amount"]}}

    monkeypatch.setattr(service, "call_rest_tool", fake_rest)
    adapter = ScriptedAdapter(runtime_name, {"customer": "شركة النور", "amount": 350}, "أُنشئت الدفعة ch_approved.")
    install_adapter(monkeypatch, adapter)

    created_run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أنشئ دفعة مالية بمبلغ 350 لشركة النور."},
    )
    assert created_run.status_code == 201
    paused = created_run.json()
    assert paused["status"] == "awaiting_approval"
    assert paused["error"] is None
    assert paused["final_output"] == ""
    assert executed == []
    pending = paused["pending_approval"]
    assert pending is not None
    assert pending["tool_call_id"] == "call_1"
    assert pending["tool_name"] == runtime_name
    assert pending["tool_title"] == "خدمة الفوترة"
    assert pending["integration_id"] == created["id"]
    assert pending["integration_name"] == "خدمة الفوترة"
    assert pending["integration_kind"] == "rest"
    assert pending["arguments"] == {"customer": "شركة النور", "amount": 350}
    assert "موافقتك" in pending["reason"]
    assert pending["requested_at"]
    assert [step["type"] for step in paused["steps"]] == ["llm", "approval"]
    approval_step = paused["steps"][1]
    assert approval_step["status"] == "pending"
    assert approval_step["meta"]["tool_call_id"] == "call_1"
    assert approval_step["meta"]["approval"] == "pending"
    assert len(adapter.calls) == 1

    approved_resp = client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    )
    assert approved_resp.status_code == 200
    approved = approved_resp.json()
    assert approved["id"] == paused["id"]
    assert approved["status"] == "completed"
    assert approved["pending_approval"] is None
    assert approved["final_output"] == "أُنشئت الدفعة ch_approved."
    assert approved["tool_calls"] == 1
    assert approved["llm_calls"] == 2
    assert len(approved["steps"]) == 5
    assert [step["type"] for step in approved["steps"]] == ["llm", "approval", "tool", "llm", "final"]
    approval_done = approved["steps"][1]
    assert approval_done["status"] == "success"
    assert approval_done["meta"]["approval"] == "approved"
    assert approved["steps"][2]["status"] == "success"
    assert approved["steps"][2]["meta"]["approval"] == "approved"
    assert executed == [
        {"integration_id": created["id"], "arguments": {"customer": "شركة النور", "amount": 350}}
    ]
    assert len(adapter.calls) == 2
    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert "ch_approved" in tool_message["content"]

    # التنفيذ محفوظ في السجل بالحالة النهائية وليس نسخة جديدة
    fetched = client.get(f"/api/runs/{paused['id']}").json()
    assert fetched["status"] == "completed"
    assert fetched["pending_approval"] is None
    assert fetched["steps"] == approved["steps"]

    repeat = client.post(f"/api/runs/{paused['id']}/approval", json={"decision": "approve"})
    assert repeat.status_code == 409
    assert "لا ينتظر موافقة" in repeat.json()["detail"]


def test_rejecting_sensitive_tool_skips_execution_and_lets_model_answer(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=True)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل رفض الدفعات", tools=[runtime_name])

    executed: list[Any] = []
    monkeypatch.setattr(service, "call_rest_tool", lambda integration, args: executed.append(args) or {})
    adapter = ScriptedAdapter(
        runtime_name,
        {"customer": "شركة النور", "amount": 999},
        "لم تُنشأ الدفعة لأنك رفضت العملية.",
    )
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أنشئ دفعة بمبلغ 999 لشركة النور."},
    ).json()
    assert paused["status"] == "awaiting_approval"
    assert executed == []

    rejected_resp = client.post(
        f"/api/runs/{paused['id']}/approval",
        json={"decision": "reject", "note": "المبلغ غير صحيح"},
    )
    assert rejected_resp.status_code == 200
    rejected = rejected_resp.json()
    assert rejected["status"] == "completed"
    assert rejected["pending_approval"] is None
    assert rejected["final_output"] == "لم تُنشأ الدفعة لأنك رفضت العملية."
    assert rejected["tool_calls"] == 1
    assert executed == []
    assert [step["type"] for step in rejected["steps"]] == ["llm", "approval", "tool", "llm", "final"]
    approval_step = rejected["steps"][1]
    assert approval_step["status"] == "error"
    assert approval_step["meta"]["approval"] == "rejected"
    assert approval_step["meta"]["note"] == "المبلغ غير صحيح"
    assert "المبلغ غير صحيح" in approval_step["detail"]
    tool_step = rejected["steps"][2]
    assert tool_step["status"] == "error"
    assert tool_step["meta"]["approval"] == "rejected"
    assert "رفض المستخدم" in tool_step["detail"]
    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert '"ok": false' in tool_message["content"]
    assert "رفض المستخدم" in tool_message["content"]


def test_awaiting_run_is_listed_filterable_and_counted_without_completing(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=True)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل عدّ الانتظار", tools=[runtime_name])
    monkeypatch.setattr(service, "call_rest_tool", lambda integration, args: {"status": 200, "data": {}})
    adapter = ScriptedAdapter(runtime_name, {"customer": "عميل", "amount": 10}, "تم.")
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "أنشئ دفعة صغيرة."}
    ).json()
    assert paused["status"] == "awaiting_approval"

    awaiting = client.get("/api/runs", params={"status": "awaiting_approval"}).json()
    assert awaiting["total"] == 1
    assert awaiting["items"][0]["id"] == paused["id"]
    assert awaiting["items"][0]["pending_approval"]["integration_id"] == created["id"]
    completed = client.get("/api/runs", params={"status": "completed"}).json()
    assert all(item["id"] != paused["id"] for item in completed["items"])

    stats = client.get("/api/stats").json()
    assert stats["runs_count"] == 5
    assert stats["completed_count"] == 4
    assert stats["failed_count"] == 0

    # أداة غير حساسة لا تنتظر موافقة؛ طلب الموافقة على تنفيذ مكتمل يعيد 409
    wrong_run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ما الذي تستطيع فعله؟"},
    ).json()
    # نتجاهل حالة الانتظار السابقة: نختبر الموافقة على تنفيذ غير موجود وعلى تنفيذ غير منتظر
    assert client.post("/api/runs/999999/approval", json={"decision": "approve"}).status_code == 404
    assert wrong_run["id"] != paused["id"]
    client.post(
        f"/api/runs/{paused['id']}/approval",
        json={"decision": "approve"},
    )
    assert client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    ).status_code == 409


def test_approval_for_deleted_agent_marks_run_failed(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=True)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل سيُحذف", tools=[runtime_name])
    monkeypatch.setattr(service, "call_rest_tool", lambda integration, args: {"status": 200, "data": {}})
    adapter = ScriptedAdapter(runtime_name, {"customer": "عميل", "amount": 10}, "تم.")
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "أنشئ دفعة ثم احذف الوكيل."}
    ).json()
    assert paused["status"] == "awaiting_approval"
    assert client.delete(f"/api/agents/{agent['id']}").status_code == 200

    result = client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    )
    assert result.status_code == 200
    failed = result.json()
    assert failed["status"] == "failed"
    assert failed["pending_approval"] is None
    assert "لم يعد موجوداً" in failed["error"]
    assert failed["steps"][-1]["type"] == "error"
    assert failed["steps"][-1]["title"] == "تعذّر استئناف التنفيذ"
    # لا يمكن استئناف التنفيذ الفاشل مرة أخرى
    assert client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    ).status_code == 409


def test_multiple_sensitive_calls_require_separate_approvals(client, monkeypatch):
    from backend.app.integrations import service

    created = client.post("/api/integrations", json=rest_payload(approval_required=True)).json()
    runtime_name = created["tools"][0]["runtime_name"]
    agent = make_agent(client, name="وكيل دفعات متعددة", tools=[runtime_name])
    executed: list[dict[str, Any]] = []
    monkeypatch.setattr(
        service,
        "call_rest_tool",
        lambda integration, args: executed.append(args)
        or {"status": 201, "data": {"id": f"ch_{len(executed)}"}},
    )

    from backend.app.runtime.providers import LLMResponse, ToolCall

    class MultiCallAdapter:
        def __init__(self) -> None:
            self.calls = 0

        async def complete(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(
                    tool_calls=[
                        ToolCall(id="call_a", name=runtime_name, arguments={"customer": "أحمد", "amount": 1}),
                        ToolCall(id="call_b", name=runtime_name, arguments={"customer": "بدر", "amount": 2}),
                    ],
                    input_tokens=10,
                    output_tokens=5,
                )
            return LLMResponse(content="نُفِّذت الدفعتان بعد الموافقتين.", input_tokens=10, output_tokens=5)

    adapter = MultiCallAdapter()
    install_adapter(monkeypatch, adapter)  # type: ignore[arg-type]

    first = client.post(
        "/api/runs", json={"agent_id": agent["id"], "task": "أنشئ دفعتين."}
    ).json()
    assert first["status"] == "awaiting_approval"
    assert first["pending_approval"]["tool_call_id"] == "call_a"
    assert executed == []

    second_resp = client.post(
        f"/api/runs/{first['id']}/approval",
        json={"decision": "approve", "note": "الموافقة الأولى"},
    )
    assert second_resp.status_code == 200
    second = second_resp.json()
    # بعد الموافقة على الأولى يتوقف التنفيذ مجدداً عند الثانية
    assert second["status"] == "awaiting_approval"
    assert second["pending_approval"]["tool_call_id"] == "call_b"
    assert executed == [{"customer": "أحمد", "amount": 1}]
    assert [step["type"] for step in second["steps"]] == [
        "llm",
        "approval",
        "tool",
        "approval",
    ]
    assert second["steps"][1]["status"] == "success"
    assert second["steps"][3]["status"] == "pending"

    final_resp = client.post(
        f"/api/runs/{first['id']}/approval",
        json={"decision": "approve", "note": "الموافقة الثانية"},
    )
    assert final_resp.status_code == 200
    final = final_resp.json()
    assert final["status"] == "completed"
    assert final["pending_approval"] is None
    assert executed == [
        {"customer": "أحمد", "amount": 1},
        {"customer": "بدر", "amount": 2},
    ]
    assert final["tool_calls"] == 2
    assert [step["type"] for step in final["steps"]] == [
        "llm",
        "approval",
        "tool",
        "approval",
        "tool",
        "llm",
        "final",
    ]
    assert all(
        step["status"] == "success"
        for step in final["steps"]
        if step["type"] in ("approval", "tool")
    )
    assert final["steps"][1]["meta"]["note"] == "الموافقة الأولى"
    assert final["steps"][3]["meta"]["note"] == "الموافقة الثانية"
