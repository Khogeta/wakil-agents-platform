"""عملاء التكاملات الخارجية: MCP عبر Streamable HTTP وواجهات REST المهيكلة."""
from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import httpx

from ..tools.base import ToolInputError
from .store import StoredIntegration

DEFAULT_TIMEOUT = 25.0
MAX_RESULT_CHARS = 12000
_FORBIDDEN_HEADERS = {
    "accept",
    "connection",
    "content-length",
    "content-type",
    "cookie",
    "host",
    "mcp-session-id",
    "proxy-authorization",
    "transfer-encoding",
}
_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_PATH_PARAM_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MCP_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_.:/-]{1,128}$")


class IntegrationError(Exception):
    """خطأ في إعداد التكامل أو في الاتصال بخدمته الخارجية برسالة عربية."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ------------------------------ التحقق من الإعدادات ------------------------------


def validate_endpoint_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise IntegrationError("أدخل عنوان الخدمة الخارجية.")
    if any(char.isspace() or ord(char) < 32 for char in value):
        raise IntegrationError("عنوان الخدمة يجب ألا يحتوي على مسافات أو أسطر جديدة.")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise IntegrationError("رقم المنفذ في عنوان الخدمة غير صالح.") from exc
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or port == 0
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise IntegrationError(
            "عنوان الخدمة غير صالح. استخدم عنواناً كاملاً يبدأ بـ http:// أو https:// دون "
            "اسم مستخدم أو كلمة مرور أو معاملات استعلام؛ ضع الأسرار في حقول المصادقة."
        )
    return value


def validate_headers(raw: dict[str, str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for index, (raw_name, raw_value) in enumerate((raw or {}).items()):
        if index >= 20:
            raise IntegrationError("يمكن إضافة 20 ترويسة HTTP كحد أقصى.")
        name = str(raw_name).strip()
        value = str(raw_value).strip()
        if not name or not _HEADER_NAME_RE.fullmatch(name):
            raise IntegrationError(f"اسم الترويسة «{name}» غير صالح.")
        if name.lower() in _FORBIDDEN_HEADERS:
            raise IntegrationError(
                f"الترويسة «{name}» محجوزة. استخدم حقول المصادقة أو اترك الترويسات التي "
                "يضبطها العميل تلقائياً."
            )
        if any(char in value for char in ("\r", "\n")):
            raise IntegrationError(f"قيمة الترويسة «{name}» يجب ألا تحتوي على أسطر جديدة.")
        if len(value) > 2000:
            raise IntegrationError(f"قيمة الترويسة «{name}» طويلة جداً.")
        result[name] = value
    return result


def validate_auth_header(raw: str) -> str:
    name = (raw or "").strip()
    if not name or not _HEADER_NAME_RE.fullmatch(name) or name.lower() in _FORBIDDEN_HEADERS:
        raise IntegrationError("اسم ترويسة المصادقة غير صالح. مثال صالح: X-API-Key.")
    return name


def slugify_tool_name(raw: str, *, fallback: str = "tool") -> str:
    value = (raw or "").strip().lower()
    value = _SLUG_RE.sub("_", value).strip("_-")
    value = re.sub(r"_+", "_", value)
    if not value:
        value = fallback
    if not value[0].isalnum():
        value = f"t_{value}"
    return value[:40].rstrip("_-") or fallback


def validate_tool_name(raw: str) -> str:
    value = (raw or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", value):
        raise IntegrationError(
            "اسم أداة REST يجب أن يبدأ بحرف أو رقم ويحتوي أحرفاً لاتينية وأرقاماً و«_» أو «-» "
            "(حتى 40 خانة، دون مسافات)."
        )
    return value


def validate_input_schema(raw: dict[str, Any] | None) -> dict[str, Any]:
    if raw is None or raw == {}:
        return {"type": "object", "properties": {}}
    if not isinstance(raw, dict):
        raise IntegrationError("مخطط المدخلات يجب أن يكون كائن JSON (JSON Schema).")
    try:
        serialized = json.dumps(raw, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise IntegrationError("مخطط المدخلات ليس JSON صالحاً.") from exc
    if len(serialized) > 20000:
        raise IntegrationError("مخطط المدخلات كبير جداً (الحد 20,000 حرف).")
    schema = json.loads(serialized)
    schema_type = schema.get("type", "object")
    if schema_type != "object":
        raise IntegrationError("مخطط المدخلات يجب أن يكون من النوع object ليمثل حقول الأداة.")
    schema["type"] = "object"
    properties = schema.get("properties", {})
    if properties is None:
        properties = {}
    if not isinstance(properties, dict) or any(not isinstance(value, dict) for value in properties.values()):
        raise IntegrationError("الحقل properties في مخطط المدخلات يجب أن يكون كائن JSON لكل حقل.")
    schema["properties"] = properties
    required = schema.get("required", [])
    if required is None:
        required = []
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise IntegrationError("الحقل required في مخطط المدخلات يجب أن يكون قائمة أسماء حقول.")
    missing_required = [item for item in required if item not in properties]
    if missing_required:
        raise IntegrationError(
            "الحقول الإلزامية غير معرفة في properties: " + "، ".join(missing_required)
        )
    if required:
        schema["required"] = required
    else:
        schema.pop("required", None)
    return schema


def mcp_headers(
    *,
    auth_type: str,
    auth_header: str,
    auth_secret: str | None,
    headers: dict[str, str],
) -> dict[str, str]:
    merged = dict(headers)
    if auth_type == "bearer" and auth_secret:
        merged["Authorization"] = f"Bearer {auth_secret}"
    elif auth_type == "header" and auth_secret:
        merged[auth_header or "X-API-Key"] = auth_secret
    return merged


def secret_mask(secret: str | None) -> str:
    if not secret:
        return ""
    if len(secret) <= 4:
        return "••••"
    return f"••••{secret[-4:]}"


# ------------------------------ التحقق من المدخلات ------------------------------


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return True


def validate_arguments(schema: dict[str, Any], arguments: Any) -> dict[str, Any]:
    """تحقق عربي مبسط من مدخلات الأداة الخارجية وفق JSON Schema الخاص بها."""
    if not isinstance(arguments, dict):
        raise ToolInputError("مدخلات الأداة الخارجية يجب أن تكون كائن JSON.")
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = schema.get("required") if isinstance(schema.get("required"), list) else []
    for field in required:
        if field not in arguments or arguments[field] is None:
            raise ToolInputError(f"الحقل «{field}» مطلوب لتنفيذ هذه الأداة.")
    for field, value in arguments.items():
        spec = properties.get(field)
        if not isinstance(spec, dict):
            if schema.get("additionalProperties") is False:
                raise ToolInputError(f"الحقل «{field}» غير مسموح في مخطط هذه الأداة.")
            continue
        expected = spec.get("type")
        expected_types = [expected] if isinstance(expected, str) else expected if isinstance(expected, list) else []
        if expected_types and value is not None and not any(
            isinstance(item, str) and _matches_type(value, item) for item in expected_types
        ):
            raise ToolInputError(f"نوع قيمة الحقل «{field}» غير مطابق للمخطط ({', '.join(map(str, expected_types))}).")
        if "enum" in spec and isinstance(spec["enum"], list) and value not in spec["enum"]:
            raise ToolInputError(f"قيمة الحقل «{field}» يجب أن تكون إحدى القيم المسموحة: {spec['enum']}.")
        if isinstance(value, str):
            if isinstance(spec.get("minLength"), int) and len(value) < spec["minLength"]:
                raise ToolInputError(f"قيمة الحقل «{field}» أقصر من الحد الأدنى ({spec['minLength']}).")
            if isinstance(spec.get("maxLength"), int) and len(value) > spec["maxLength"]:
                raise ToolInputError(f"قيمة الحقل «{field}» أطول من الحد الأقصى ({spec['maxLength']}).")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if isinstance(spec.get("minimum"), (int, float)) and value < spec["minimum"]:
                raise ToolInputError(f"قيمة الحقل «{field}» أقل من الحد الأدنى ({spec['minimum']}).")
            if isinstance(spec.get("maximum"), (int, float)) and value > spec["maximum"]:
                raise ToolInputError(f"قيمة الحقل «{field}» أكبر من الحد الأقصى ({spec['maximum']}).")
        if isinstance(value, list):
            if isinstance(spec.get("minItems"), int) and len(value) < spec["minItems"]:
                raise ToolInputError(f"عدد عناصر الحقل «{field}» أقل من الحد الأدنى ({spec['minItems']}).")
            if isinstance(spec.get("maxItems"), int) and len(value) > spec["maxItems"]:
                raise ToolInputError(f"عدد عناصر الحقل «{field}» أكبر من الحد الأقصى ({spec['maxItems']}).")
    return arguments


def _limit_payload(data: Any, limit: int = MAX_RESULT_CHARS) -> Any:
    try:
        serialized = json.dumps(data, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return {"text": str(data)[:limit]}
    if len(serialized) <= limit:
        return data
    return {
        "truncated": True,
        "preview": serialized[:limit],
        "note": "اقتُطعت نتيجة الأداة الخارجية لتجاوزها الحد المسموح في سياق النموذج.",
    }


# ------------------------------ عميل MCP (Streamable HTTP) ------------------------------


def _parse_sse_messages(text: str) -> list[Any]:
    messages: list[Any] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n\n+", normalized):
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        raw = "\n".join(data_lines).strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            messages.extend(parsed)
        else:
            messages.append(parsed)
    return messages


def _pick_rpc_response(messages: list[Any], expected_id: Any) -> dict[str, Any]:
    for item in messages:
        if isinstance(item, dict) and item.get("id") == expected_id and ("result" in item or "error" in item):
            return item
    for item in messages:
        if isinstance(item, dict) and str(item.get("id")) == str(expected_id) and ("result" in item or "error" in item):
            return item
    for item in messages:
        if isinstance(item, dict) and ("result" in item or "error" in item):
            return item
    raise IntegrationError("لم يُعد خادم MCP استجابة JSON-RPC صالحة.")


def _rpc_error_message(error: Any) -> str:
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        code = error.get("code")
        if message:
            return f"{message} (رمز {code})" if code is not None else message
    return str(error or "خطأ غير معروف")


def normalize_mcp_tool_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise IntegrationError("استجابة أداة MCP غير متوقعة.")
    text_parts: list[str] = []
    content = result.get("content")
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                text_parts.append(str(part.get("text") or ""))
            elif part.get("type") == "resource":
                resource = part.get("resource")
                if isinstance(resource, dict):
                    if "text" in resource:
                        text_parts.append(str(resource.get("text") or ""))
                    elif resource.get("uri"):
                        text_parts.append(str(resource.get("uri")))
            elif part.get("type") == "resource_link":
                text_parts.append(str(part.get("uri") or part.get("name") or ""))
            else:
                text_parts.append(json.dumps(part, ensure_ascii=False))
    text = "\n".join(part for part in text_parts if part).strip()
    if result.get("isError"):
        detail = text[:600] if text else "أعاد خادم MCP خطأ دون تفاصيل."
        raise IntegrationError(f"أعادت أداة MCP خطأ: {detail}")
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        data: dict[str, Any] = dict(structured)
        if text and "text" not in data:
            data["text"] = text
    elif text:
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            data = {"text": text}
        else:
            data = parsed if isinstance(parsed, dict) else {"result": parsed}
        if "text" in data and text and len(text) <= 4000:
            data.setdefault("text", text)
    else:
        data = {"content": content if isinstance(content, list) else []}
    return _limit_payload(data)


class McpHttpClient:
    """عميل MCP مصغّر يدعم النقل Streamable HTTP (JSON وSSE) واكتشاف الأدوات واستدعاءها."""

    CLIENT_PROTOCOL = "2025-06-18"

    def __init__(
        self,
        integration: StoredIntegration,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        access_token: str | None = None,
    ) -> None:
        self.integration = integration
        self.timeout = timeout
        self._request_id = 0
        self._session_id: str | None = None
        self._protocol = self.CLIENT_PROTOCOL
        self._client: httpx.Client | None = None
        self._access_token = access_token

    def _headers(self, *, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self.integration.headers,
            **mcp_headers(
                auth_type=self.integration.auth_type,
                auth_header=self.integration.auth_header,
                auth_secret=self.integration.auth_secret,
                headers={},
            ),
        }
        if self.integration.auth_type == "oauth" and self._access_token:
            # رمز OAuth يُدار محلياً ويتجدد تلقائياً؛ لا يُسمح لترويسة مخصصة بتجاوزه.
            headers["Authorization"] = f"Bearer {self._access_token}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self._protocol:
            headers["MCP-Protocol-Version"] = self._protocol
        if extra:
            headers.update(extra)
        return headers

    def _describe_http_error(self, response: httpx.Response) -> str:
        status_code = response.status_code
        if status_code == 401:
            if self.integration.auth_type == "oauth":
                return (
                    "انتهت صلاحية ربط الحساب عبر OAuth أو رفضه خادم MCP. "
                    "أعد ربط الحساب من صفحة «التكاملات»."
                )
            return "رفض خادم MCP بيانات المصادقة. تحقق من المفتاح أو الترويسة."
        if status_code == 403:
            if self.integration.auth_type == "oauth":
                return (
                    "رفض خادم MCP صلاحيات الحساب المرتبط (HTTP 403). تحقق من النطاقات "
                    "الممنوحة أو أعد الربط بحساب يملك الصلاحية."
                )
            return "رفض خادم MCP بيانات المصادقة. تحقق من المفتاح أو الترويسة."
        if status_code == 404:
            return "عنوان خادم MCP غير موجود (404). تحقق من المسار الكامل لعنوان البروتوكول."
        if status_code == 405:
            return "خادم MCP لا يقبل طريقة الطلب المستخدمة. تأكد من أنه يدعم Streamable HTTP."
        if status_code == 429:
            return "تجاوزت طلبات خادم MCP الحد المسموح. حاول لاحقاً."
        if status_code >= 500:
            return f"خدمة MCP تواجه خطأً داخلياً (HTTP {status_code}). حاول لاحقاً."
        body = re.sub(r"\s+", " ", response.text or "").strip()
        if body:
            return f"رفض خادم MCP الطلب (HTTP {status_code}): {body[:220]}"
        return f"رفض خادم MCP الطلب (HTTP {status_code})."

    def _send_post(self, payload: dict[str, Any]) -> httpx.Response:
        assert self._client is not None
        try:
            return self._client.post(
                self.integration.endpoint,
                json=payload,
                headers=self._headers(),
            )
        except httpx.TimeoutException as exc:
            raise IntegrationError("انتهت مهلة الاتصال بخادم MCP. تحقق من العنوان أو حاول لاحقاً.") from exc
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "تعذّر الاتصال بخادم MCP. تحقق من العنوان ومن الاتصال بالشبكة."
            ) from exc

    def _post(
        self,
        payload: dict[str, Any],
        *,
        expect_response: bool = True,
    ) -> tuple[dict[str, Any] | None, httpx.Response]:
        response = self._send_post(payload)
        if (
            response.status_code == 401
            and self.integration.auth_type == "oauth"
            and self._access_token
        ):
            # الرمز انتهت صلاحيته أو أُبطل: نجدّده مرة واحدة ثم نعيد المحاولة.
            from .oauth import refresh_oauth_token

            new_token = refresh_oauth_token(
                self.integration.id,
                failed_access_token=self._access_token,
            )
            if new_token:
                self._access_token = new_token
                response = self._send_post(payload)
        if response.status_code >= 400:
            raise IntegrationError(self._describe_http_error(response))
        if not expect_response:
            return None, response
        content_type = response.headers.get("content-type", "").lower()
        text = response.text or ""
        if "text/event-stream" in content_type:
            messages = _parse_sse_messages(text)
        else:
            if not text.strip():
                raise IntegrationError("أعاد خادم MCP استجابة فارغة دون بيانات JSON-RPC.")
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise IntegrationError("أعاد خادم MCP محتوى غير صالح (ليس JSON أو SSE).") from exc
            messages = parsed if isinstance(parsed, list) else [parsed]
        picked = _pick_rpc_response(messages, payload.get("id"))
        if "error" in picked and picked["error"] is not None:
            raise IntegrationError(f"رفض خادم MCP الطلب: {_rpc_error_message(picked['error'])}")
        result = picked.get("result")
        if not isinstance(result, dict):
            raise IntegrationError("استجابة خادم MCP لا تحتوي على كائن result صالح.")
        return result, response

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._request_id += 1
        payload = {"jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params}
        result, _ = self._post(payload)
        assert result is not None
        return result

    def initialize(self) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": self.CLIENT_PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "wakil", "version": "0.1.0"},
            },
        }
        self._request_id = 1
        result, response = self._post(payload)
        assert result is not None
        server_protocol = result.get("protocolVersion")
        if isinstance(server_protocol, str) and server_protocol.strip():
            self._protocol = server_protocol.strip()
        self._session_id = response.headers.get("mcp-session-id") or self._session_id
        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        try:
            self._post(notification, expect_response=False)
        except IntegrationError:
            # بعض الخوادم تكتفي باستجابة initialize ولا تطلب إشعار الجاهزية.
            pass
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(20):
            result = self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            page = result.get("tools")
            if not isinstance(page, list):
                raise IntegrationError("استجابة tools/list من خادم MCP لا تحتوي على قائمة أدوات.")
            for item in page:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name or not _MCP_TOOL_NAME_RE.fullmatch(name):
                    continue
                schema = item.get("inputSchema")
                if not isinstance(schema, dict):
                    schema = {"type": "object", "properties": {}}
                try:
                    schema = validate_input_schema(schema)
                except IntegrationError:
                    schema = {"type": "object", "properties": {}}
                annotations = item.get("annotations") if isinstance(item.get("annotations"), dict) else {}
                tools.append(
                    {
                        "name": name,
                        "description": str(item.get("description") or "").strip()[:1000],
                        "parameters": schema,
                        "read_only_hint": bool(annotations.get("readOnlyHint")),
                    }
                )
                if len(tools) >= 100:
                    return tools
            next_cursor = result.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        return normalize_mcp_tool_result(result)

    def __enter__(self) -> "McpHttpClient":
        self._client = httpx.Client(
            timeout=httpx.Timeout(self.timeout, connect=10.0),
            follow_redirects=False,
            trust_env=False,
        )
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


def _mcp_access_token(integration: StoredIntegration) -> str | None:
    if integration.auth_type != "oauth":
        return None
    from .oauth import get_valid_access_token

    return get_valid_access_token(integration)


def discover_mcp_tools(integration: StoredIntegration) -> list[dict[str, Any]]:
    access_token = _mcp_access_token(integration)
    with McpHttpClient(integration, access_token=access_token) as client:
        client.initialize()
        return client.list_tools()


def call_mcp_tool(integration: StoredIntegration, original_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    access_token = _mcp_access_token(integration)
    with McpHttpClient(integration, access_token=access_token) as client:
        client.initialize()
        return client.call_tool(original_name, arguments)


# ------------------------------ عميل REST ------------------------------


def _build_rest_url(endpoint: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    parsed = urlsplit(endpoint)
    consumed: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        field = match.group(1)
        if field not in arguments:
            raise ToolInputError(f"الحقل «{field}» مطلوب في مسار عنوان الخدمة.")
        consumed.add(field)
        value = arguments[field]
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif value is None:
            raise ToolInputError(f"الحقل «{field}» في المسار لا يمكن أن يكون فارغاً.")
        else:
            rendered = str(value)
        return quote(rendered, safe="")

    path = _PATH_PARAM_RE.sub(replace, parsed.path or "/")
    if "{" in path or "}" in path:
        raise IntegrationError("عنوان REST يحتوي على قوس مجهول في قالب المسار.")
    url = urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))
    remaining = {key: value for key, value in arguments.items() if key not in consumed}
    return url, remaining


def _describe_rest_error(response: httpx.Response) -> str:
    status_code = response.status_code
    if status_code in (401, 403):
        return "رفضت خدمة REST بيانات المصادقة. تحقق من المفتاح أو ترويسة المصادقة."
    if status_code == 404:
        return "مسار خدمة REST غير موجود (404). تحقق من العنوان والمسار."
    if status_code == 429:
        return "تجاوزت طلبات خدمة REST الحد المسموح. حاول لاحقاً."
    if status_code >= 500:
        return f"خدمة REST تواجه خطأً داخلياً (HTTP {status_code}). حاول لاحقاً."
    body = re.sub(r"\s+", " ", response.text or "").strip()
    if body:
        return f"رفضت خدمة REST الطلب (HTTP {status_code}): {body[:220]}"
    return f"رفضت خدمة REST الطلب (HTTP {status_code})."


def call_rest_tool(integration: StoredIntegration, arguments: dict[str, Any], *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    method = (integration.rest_method or "GET").upper()
    url, remaining = _build_rest_url(integration.endpoint, arguments)
    headers = {
        **integration.headers,
        **mcp_headers(
            auth_type=integration.auth_type,
            auth_header=integration.auth_header,
            auth_secret=integration.auth_secret,
            headers={},
        ),
    }
    params: dict[str, Any] | None = None
    body: dict[str, Any] | None = None
    if method in ("GET", "DELETE"):
        params = remaining or None
    else:
        body = remaining
    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response = client.request(method, url, headers=headers, params=params, json=body)
    except httpx.TimeoutException as exc:
        raise IntegrationError("انتهت مهلة الاتصال بخدمة REST. تحقق من العنوان أو حاول لاحقاً.") from exc
    except httpx.HTTPError as exc:
        raise IntegrationError("تعذّر الاتصال بخدمة REST. تحقق من العنوان ومن الاتصال بالشبكة.") from exc
    if response.status_code >= 400:
        raise IntegrationError(_describe_rest_error(response))
    if response.status_code == 204 or not (response.text or "").strip():
        payload: Any = None
    else:
        content_type = response.headers.get("content-type", "").lower()
        text = response.text or ""
        try:
            payload = response.json() if "json" in content_type or text.lstrip().startswith(("{", "[")) else text
        except (json.JSONDecodeError, ValueError):
            payload = text
    data: dict[str, Any] = {"status": response.status_code, "method": method, "data": payload}
    if isinstance(payload, str):
        data["data"] = payload[:8000]
    return _limit_payload(data)


def timed(callable_obj: Any, *args: Any, **kwargs: Any) -> tuple[Any, int]:
    started = time.perf_counter()
    value = callable_obj(*args, **kwargs)
    return value, int((time.perf_counter() - started) * 1000)


# اسم بديل مفيد للاختبارات المباشرة
build_query_string = urlencode
