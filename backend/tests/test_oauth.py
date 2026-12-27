"""اختبارات ربط حسابات خوادم MCP عبر OAuth 2.1 من المتصفح.

تستخدم الاختبارات خادماً محلياً وهمياً يجسّد خادم MCP وخادم التفويض معاً:
- تسجيل ديناميكي لعملاء OAuth (DCR) أو عميل يدوي (Client ID/Secret).
- تفويض Authorization Code مع PKCE S256 وstate وresource.
- إصدار رموز وصول وتجديد وتدويرها وإبطالها.
"""
from __future__ import annotations

import base64
import hashlib
import itertools
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest


FAKE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "drive.search",
        "description": "ابحث في ملفات Google Drive.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "drive.read_file",
        "description": "اقرأ محتوى ملف من Google Drive.",
        "inputSchema": {
            "type": "object",
            "properties": {"file_id": {"type": "string"}},
            "required": ["file_id"],
        },
    },
]


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _flatten_query(query: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(query, keep_blank_values=True).items()}


class _FakeOAuthMcpHandler(BaseHTTPRequestHandler):
    server_version = "FakeOAuthMcp/1.0"

    @property
    def fake(self) -> "FakeOAuthMcpServer":
        return self.server.fake  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    # ------------------------------ أدوات الإرسال ------------------------------

    def _send_json(
        self,
        status_code: int,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status_code: int, *, headers: dict[str, str] | None = None) -> None:
        self.send_response(status_code)
        self.send_header("Content-Length", "0")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _read_body(self) -> bytes:
        length = int(self.headers.get("content-length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    # ------------------------------ GET ------------------------------

    def do_GET(self) -> None:  # noqa: N802
        fake = self.fake
        parsed = urlsplit(self.path)
        if parsed.path in (
            "/.well-known/oauth-protected-resource/mcp",
            "/.well-known/oauth-protected-resource",
        ):
            if fake.protected_metadata_mode != "well-known":
                self._send_json(404, {"error": "not_found"})
                return
            self._send_json(
                200,
                {
                    "resource": f"{fake.base}/mcp",
                    "authorization_servers": [fake.base],
                    "scopes_supported": ["drive.file", "drive.readonly"],
                },
            )
            return
        if parsed.path == "/custom-pr-meta":
            self._send_json(
                200,
                {
                    "resource": f"{fake.base}/mcp",
                    "authorization_servers": [fake.base],
                },
            )
            return
        if parsed.path in (
            "/.well-known/oauth-authorization-server",
            "/.well-known/openid-configuration",
        ):
            metadata: dict[str, Any] = {
                "issuer": fake.base,
                "authorization_endpoint": f"{fake.base}/authorize",
                "token_endpoint": f"{fake.base}/token",
                "revocation_endpoint": f"{fake.base}/revoke",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": list(fake.auth_methods),
            }
            if fake.allow_dcr:
                metadata["registration_endpoint"] = f"{fake.base}/register"
            self._send_json(200, metadata)
            return
        if parsed.path == "/authorize":
            self._handle_authorize(_flatten_query(parsed.query))
            return
        self._send_json(404, {"error": "not_found"})

    def _handle_authorize(self, query: dict[str, str]) -> None:
        fake = self.fake
        fake.authorize_requests.append(query)
        client_id = query.get("client_id", "")
        redirect_uri = query.get("redirect_uri", "")
        if (
            query.get("response_type") != "code"
            or client_id not in fake.registered_clients
            or not redirect_uri
            or not query.get("state")
            or query.get("code_challenge_method") != "S256"
            or not query.get("code_challenge")
        ):
            self._send_empty(400)
            return
        code = f"code-{next(fake.code_counter)}"
        fake.codes[code] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": query["code_challenge"],
            "resource": query.get("resource", ""),
            "scope": query.get("scope", ""),
        }
        separator = "&" if "?" in redirect_uri else "?"
        location = f"{redirect_uri}{separator}{urlencode({'code': code, 'state': query['state']})}"
        self._send_empty(302, headers={"Location": location})

    # ------------------------------ POST ------------------------------

    def do_POST(self) -> None:  # noqa: N802
        fake = self.fake
        parsed = urlsplit(self.path)
        body = self._read_body()
        if parsed.path == "/register":
            self._handle_register(body)
            return
        if parsed.path == "/token":
            self._handle_token(body)
            return
        if parsed.path == "/revoke":
            form = _flatten_query(body.decode("utf-8"))
            fake.revoked.append(
                {"form": form, "authorization": self.headers.get("authorization", "")}
            )
            token = form.get("token", "")
            fake.access_tokens.pop(token, None)
            fake.refresh_tokens.pop(token, None)
            self._send_json(200, {})
            return
        if parsed.path == "/mcp":
            self._handle_mcp(body)
            return
        self._send_json(404, {"error": "not_found"})

    def _handle_register(self, body: bytes) -> None:
        fake = self.fake
        if not fake.allow_dcr:
            self._send_json(404, {"error": "registration_not_supported"})
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"error": "invalid_client_metadata"})
            return
        fake.registration_requests.append(payload)
        requested_method = str(payload.get("token_endpoint_auth_method") or "").strip().lower()
        secret: str | None = fake.dcr_client_secret
        if requested_method == "none" or not secret:
            auth_method = "none"
            secret = None
        elif requested_method in ("client_secret_post", "client_secret_basic"):
            auth_method = requested_method
        else:
            auth_method = "client_secret_basic"
        fake.registered_clients[fake.dcr_client_id] = {
            "secret": secret,
            "auth_method": auth_method,
        }
        response: dict[str, Any] = {
            "client_id": fake.dcr_client_id,
            "client_id_issued_at": 1700000000,
            "redirect_uris": payload.get("redirect_uris") or [],
            "grant_types": payload.get("grant_types") or [],
            "response_types": payload.get("response_types") or [],
            "token_endpoint_auth_method": auth_method,
        }
        if secret:
            response["client_secret"] = secret
            response["client_secret_expires_at"] = 0
        self._send_json(201, response)

    def _handle_token(self, body: bytes) -> None:
        fake = self.fake
        form = _flatten_query(body.decode("utf-8"))
        authorization = self.headers.get("authorization", "")
        if authorization.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(authorization[6:].strip()).decode("utf-8")
            except Exception:
                decoded = ":"
            client_id, _, client_secret = decoded.partition(":")
            auth_method = "client_secret_basic"
        else:
            client_id = form.get("client_id", "")
            client_secret = form.get("client_secret", "")
            auth_method = "client_secret_post" if client_secret else "none"
        fake.token_requests.append(
            {
                "form": form,
                "auth_method": auth_method,
                "authorization": authorization,
                "client_id": client_id,
                "client_secret": client_secret,
            }
        )

        if fake.token_mode == "transient_error":
            self._send_json(
                503,
                {
                    "error": "temporarily_unavailable",
                    "error_description": "try again shortly",
                },
            )
            return
        if fake.token_mode == "invalid_grant" and form.get("grant_type") == "refresh_token":
            self._send_json(
                400,
                {
                    "error": "invalid_grant",
                    "error_description": "Token has been expired or revoked.",
                },
            )
            return

        client = fake.registered_clients.get(client_id)
        if client is None:
            self._send_json(401, {"error": "invalid_client"})
            return
        registered_secret = client.get("secret")
        if registered_secret:
            if not client_secret or client_secret != registered_secret:
                self._send_json(401, {"error": "invalid_client"})
                return
        elif client_secret:
            self._send_json(401, {"error": "invalid_client"})
            return

        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            code_data = fake.codes.pop(form.get("code", ""), None)
            if code_data is None:
                self._send_json(400, {"error": "invalid_grant"})
                return
            verifier = form.get("code_verifier", "")
            if (
                code_data["client_id"] != client_id
                or code_data["redirect_uri"] != form.get("redirect_uri")
                or code_data["resource"] != form.get("resource", "")
                or not verifier
                or _pkce_challenge(verifier) != code_data["code_challenge"]
            ):
                self._send_json(
                    400,
                    {
                        "error": "invalid_grant",
                        "error_description": "PKCE or redirect validation failed",
                    },
                )
                return
            access_token = fake.issue_access(client_id)
            refresh_token = fake.issue_refresh(client_id)
            self._send_json(
                200,
                {
                    "access_token": access_token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "refresh_token": refresh_token,
                    "scope": fake.scope,
                },
            )
            return
        if grant_type == "refresh_token":
            old_refresh = form.get("refresh_token", "")
            refresh_data = fake.refresh_tokens.pop(old_refresh, None)
            if refresh_data is None or refresh_data["client_id"] != client_id:
                self._send_json(
                    400,
                    {
                        "error": "invalid_grant",
                        "error_description": "Refresh token is invalid or already used.",
                    },
                )
                return
            access_token = fake.issue_access(client_id)
            refresh_token = fake.issue_refresh(client_id)
            self._send_json(
                200,
                {
                    "access_token": access_token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "refresh_token": refresh_token,
                    "scope": fake.scope,
                },
            )
            return
        self._send_json(400, {"error": "unsupported_grant_type"})

    def _handle_mcp(self, body: bytes) -> None:
        fake = self.fake
        authorization = self.headers.get("authorization", "")
        token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
        valid = token in fake.access_tokens and token not in fake.rejected_access_tokens
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError):
            payload = {}
        record = {
            "authorized": valid,
            "authorization": authorization,
            "method": payload.get("method"),
            "payload": payload,
        }
        fake.mcp_requests.append(record)
        if not valid:
            headers: dict[str, str] = {}
            if fake.protected_metadata_mode == "header":
                headers["WWW-Authenticate"] = (
                    f'Bearer resource_metadata="{fake.base}/custom-pr-meta", '
                    'scope="drive.file"'
                )
            else:
                headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
            self._send_json(401, {"error": "invalid_token"}, headers=headers)
            return

        method = payload.get("method")
        request_id = payload.get("id")
        if method == "notifications/initialized":
            self._send_empty(202)
            return
        if method == "initialize":
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake-drive", "version": "1.0.0"},
                    },
                },
            )
            return
        if method == "tools/list":
            if fake.tools_fail:
                self._send_json(500, {"error": "tools listing failed"})
                return
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"tools": FAKE_TOOLS},
                },
            )
            return
        if method == "tools/call":
            params = payload.get("params") or {}
            result = {
                "ok": True,
                "tool": params.get("name"),
                "arguments": params.get("arguments") or {},
            }
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(result, ensure_ascii=False),
                            }
                        ]
                    },
                },
            )
            return
        self._send_json(
            200,
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": "Method not found"},
            },
        )


class FakeOAuthMcpServer:
    """خادم وهمي يجمع بين OAuth Authorization Server وMCP Resource Server."""

    def __init__(self) -> None:
        self.allow_dcr = True
        self.auth_methods = ["client_secret_post"]
        self.protected_metadata_mode = "well-known"
        self.dcr_client_id = "dcr-client"
        self.dcr_client_secret = "dcr-secret"
        self.manual_client_id = "manual-client"
        self.manual_client_secret = "manual-secret"
        self.scope = "drive.file drive.readonly"
        self.token_mode = "ok"
        self.tools_fail = False
        self.registered_clients: dict[str, dict[str, Any]] = {
            self.manual_client_id: {"secret": self.manual_client_secret, "auth_method": "manual"}
        }
        self.codes: dict[str, dict[str, Any]] = {}
        self.access_tokens: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, dict[str, Any]] = {}
        self.rejected_access_tokens: set[str] = set()
        self.registration_requests: list[dict[str, Any]] = []
        self.authorize_requests: list[dict[str, str]] = []
        self.token_requests: list[dict[str, Any]] = []
        self.mcp_requests: list[dict[str, Any]] = []
        self.revoked: list[dict[str, Any]] = []
        self.code_counter = itertools.count(1)
        self.access_counter = itertools.count(1)
        self.refresh_counter = itertools.count(1)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base = ""

    def issue_access(self, client_id: str) -> str:
        token = f"access-{next(self.access_counter)}"
        self.access_tokens[token] = {"client_id": client_id}
        return token

    def issue_refresh(self, client_id: str) -> str:
        token = f"refresh-{next(self.refresh_counter)}"
        self.refresh_tokens[token] = {"client_id": client_id}
        return token

    def start(self) -> None:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOAuthMcpHandler)
        httpd.daemon_threads = True
        httpd.fake = self  # type: ignore[attr-defined]
        self._httpd = httpd
        port = httpd.server_address[1]
        self.base = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": 0.1},
            daemon=True,
            name=f"fake-oauth-mcp-{port}",
        )
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            finally:
                self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None

    @property
    def mcp_url(self) -> str:
        return f"{self.base}/mcp"


@pytest.fixture()
def fake_oauth_server():
    server = FakeOAuthMcpServer()
    server.start()
    try:
        yield server
    finally:
        from backend.app.integrations import oauth

        for flow in list(oauth._manager._flows.values()):
            oauth.cancel_flows_for_integration(flow.integration_id)
        server.stop()


# ------------------------------ أدوات الاختبار ------------------------------


def _oauth_payload(endpoint: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "Google Drive",
        "description": "ربط ملفات Google Drive عبر خادم MCP.",
        "kind": "mcp",
        "endpoint": endpoint,
        "auth_type": "oauth",
        "approval_required": False,
        "enabled": False,
    }
    payload.update(overrides)
    return payload


def _create_oauth_integration(client, endpoint: str, **overrides: Any) -> dict[str, Any]:
    response = client.post("/api/integrations", json=_oauth_payload(endpoint, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _start_flow(
    client,
    integration_id: str,
    *,
    return_origin: str = "http://127.0.0.1:5173",
    expect_status: int = 200,
) -> dict[str, Any]:
    response = client.post(
        f"/api/integrations/{integration_id}/oauth/start",
        json={"open_browser": False, "return_origin": return_origin},
    )
    assert response.status_code == expect_status, response.text
    return response.json()


def _visit_authorization(authorization_url: str) -> tuple[dict[str, str], str, httpx.Response]:
    """يمر عبر authorization_endpoint ثم callback المحلي ويعيد (استعلام التفويض، HTML الـ callback، الاستجابة)."""
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=20.0) as http:
        authorize = http.get(authorization_url)
        assert authorize.status_code == 302, authorize.text
        callback_url = authorize.headers["location"]
        callback = http.get(callback_url)
    query = _flatten_query(urlsplit(authorization_url).query)
    return query, callback.text, callback


def _connect_via_browser(client, integration_id: str, **start_options: Any) -> tuple[dict[str, Any], str]:
    started = _start_flow(client, integration_id, **start_options)
    _, html, callback = _visit_authorization(started["authorization_url"])
    assert callback.status_code == 200, html
    return started, html


# ------------------------------ الاختبارات ------------------------------


def test_oauth_dcr_flow_discovers_tools_and_disconnect_revokes(client, fake_oauth_server):
    server = fake_oauth_server
    created = _create_oauth_integration(client, server.mcp_url)
    integration_id = created["id"]
    assert created["auth_type"] == "oauth"
    assert created["oauth_connected"] is False
    assert created["oauth_has_refresh_token"] is False
    assert created["oauth_client_id"] == ""
    assert created["enabled"] is False
    assert created["tools_count"] == 0
    for forbidden in ("oauth_access_token", "oauth_refresh_token", "oauth_client_secret"):
        assert forbidden not in created
    assert "oauth_client_secret" not in json.dumps(created)

    started = _start_flow(client, integration_id)
    assert started["status"] == "pending"
    assert started["browser_opened"] is False
    assert started["authorization_url"].startswith(f"{server.base}/authorize?")
    assert started["redirect_uri"].startswith("http://127.0.0.1:")
    assert started["redirect_uri"].endswith("/callback")

    # التسجيل الديناميكي (DCR) نُفِّذ لأن الخادم يعلن registration_endpoint.
    assert len(server.registration_requests) == 1
    registration = server.registration_requests[0]
    assert registration["client_name"] == "Wakil"
    assert registration["redirect_uris"] == [started["redirect_uri"]]
    assert set(registration["grant_types"]) == {"authorization_code", "refresh_token"}
    assert registration["response_types"] == ["code"]
    assert registration["token_endpoint_auth_method"] == "client_secret_post"

    stored_after_start = client.get(f"/api/integrations/{integration_id}")
    assert stored_after_start.status_code == 200
    stored_data = stored_after_start.json()
    assert stored_data["oauth_client_id"] == "dcr-client"
    assert stored_data["oauth_client_source"] == "dynamic"
    assert stored_data["oauth_has_client_secret"] is True
    assert stored_data["oauth_connected"] is False
    assert "dcr-secret" not in stored_after_start.text

    pending = client.get(
        f"/api/integrations/{integration_id}/oauth/status",
        params={"state": started["state"]},
    ).json()
    assert pending["status"] == "pending"
    assert pending["authorization_url"] == started["authorization_url"]

    query, html, callback = _visit_authorization(started["authorization_url"])
    assert callback.status_code == 200
    assert "تم ربط الحساب" in html
    assert "http://127.0.0.1:5173" in html
    assert query["response_type"] == "code"
    assert query["client_id"] == "dcr-client"
    assert query["redirect_uri"] == started["redirect_uri"]
    assert query["state"] == started["state"]
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"]
    assert query["scope"] == "drive.file drive.readonly"
    assert query["resource"] == server.mcp_url
    assert "access_type" not in query
    assert "prompt" not in query

    # تبادل الرمز استخدم PKCE S256 وresource ومصادقة client_secret_post.
    assert len(server.token_requests) == 1
    token_request = server.token_requests[0]
    assert token_request["form"]["grant_type"] == "authorization_code"
    assert token_request["form"]["redirect_uri"] == started["redirect_uri"]
    assert token_request["form"]["resource"] == server.mcp_url
    assert token_request["form"]["code_verifier"]
    assert token_request["auth_method"] == "client_secret_post"
    assert token_request["client_id"] == "dcr-client"
    assert token_request["client_secret"] == "dcr-secret"
    assert (
        _pkce_challenge(token_request["form"]["code_verifier"])
        == query["code_challenge"]
    )

    # فحص MCP تم تلقائياً بالرمز الجديد واكتشف الأداتين.
    authorized_mcp = [item for item in server.mcp_requests if item["authorized"]]
    methods = [item["method"] for item in authorized_mcp]
    assert "initialize" in methods
    assert "tools/list" in methods
    assert all(
        item["authorization"] == "Bearer access-1"
        for item in authorized_mcp
        if item["method"] in ("initialize", "tools/list")
    )

    status = client.get(
        f"/api/integrations/{integration_id}/oauth/status",
        params={"state": started["state"]},
    ).json()
    assert status["status"] == "success"
    assert "اكتُشفت" in status["message"]
    assert "2" in status["message"]
    assert status["authorization_url"] is None

    connected_resp = client.get(f"/api/integrations/{integration_id}")
    connected = connected_resp.json()
    assert connected["enabled"] is True
    assert connected["oauth_connected"] is True
    assert connected["oauth_has_refresh_token"] is True
    assert connected["oauth_client_source"] == "dynamic"
    assert connected["oauth_client_id"] == "dcr-client"
    assert connected["oauth_has_client_secret"] is True
    assert connected["oauth_token_expires_at"] is not None
    assert "drive.file" in connected["oauth_scope"]
    assert connected["last_status"] == "connected"
    assert connected["last_error"] == ""
    assert connected["tools_count"] == 2
    assert [tool["name"] for tool in connected["tools"]] == ["drive.search", "drive.read_file"]
    assert [tool["slug"] for tool in connected["tools"]] == ["drive_search", "drive_read_file"]
    runtime_names = [tool["runtime_name"] for tool in connected["tools"]]
    assert runtime_names == [
        f"ext_{integration_id}_drive_search",
        f"ext_{integration_id}_drive_read_file",
    ]
    assert "access-1" not in connected_resp.text
    assert "refresh-1" not in connected_resp.text
    assert "dcr-secret" not in connected_resp.text
    for forbidden in ("oauth_access_token", "oauth_refresh_token", "oauth_client_secret"):
        assert forbidden not in connected

    catalog = {tool["name"]: tool for tool in client.get("/api/tools").json()}
    for runtime_name in runtime_names:
        assert runtime_name in catalog
        assert catalog[runtime_name]["source"] == "mcp"
        assert catalog[runtime_name]["integration_id"] == integration_id

    # فصل الحساب يبطل الرمز لدى المزوّد (أفضل جهد) ويمسح الرموز ويعطّل التكامل.
    disconnected_resp = client.post(f"/api/integrations/{integration_id}/oauth/disconnect")
    assert disconnected_resp.status_code == 200, disconnected_resp.text
    disconnected = disconnected_resp.json()
    assert disconnected["oauth_connected"] is False
    assert disconnected["oauth_has_refresh_token"] is False
    assert disconnected["oauth_client_id"] == "dcr-client"
    assert disconnected["oauth_client_source"] == "dynamic"
    assert disconnected["enabled"] is False
    assert disconnected["last_status"] == "untested"
    assert disconnected["last_error"] == ""
    assert "access-1" not in disconnected_resp.text
    assert "refresh-1" not in disconnected_resp.text
    assert len(server.revoked) == 1
    assert server.revoked[0]["form"]["token"] == "refresh-1"
    assert server.revoked[0]["form"]["token_type_hint"] == "refresh_token"
    assert server.revoked[0]["form"]["client_id"] == "dcr-client"
    assert server.revoked[0]["form"]["client_secret"] == "dcr-secret"
    catalog_after = {tool["name"] for tool in client.get("/api/tools").json()}
    assert runtime_names[0] not in catalog_after

    # الفصل مرة ثانية آمن ولا يرسل إبطالاً جديداً دون رموز.
    second = client.post(f"/api/integrations/{integration_id}/oauth/disconnect")
    assert second.status_code == 200
    assert len(server.revoked) == 1


def test_oauth_manual_client_flow_preserves_and_invalidates_credentials(client, fake_oauth_server):
    server = fake_oauth_server
    server.allow_dcr = False
    server.auth_methods = ["client_secret_post"]

    created = _create_oauth_integration(
        client,
        server.mcp_url,
        oauth_client_id=server.manual_client_id,
        oauth_client_secret=server.manual_client_secret,
    )
    integration_id = created["id"]
    assert created["oauth_client_id"] == "manual-client"
    assert created["oauth_client_source"] == "manual"
    assert created["oauth_has_client_secret"] is True
    assert server.manual_client_secret not in json.dumps(created)

    started, html = _connect_via_browser(
        client, integration_id, return_origin="http://127.0.0.1:8000"
    )
    assert "تم ربط الحساب" in html
    assert "http://127.0.0.1:8000" in html
    assert server.registration_requests == []
    query = _flatten_query(urlsplit(started["authorization_url"]).query)
    assert query["client_id"] == "manual-client"
    assert len(server.token_requests) == 1
    token_request = server.token_requests[0]
    assert token_request["auth_method"] == "client_secret_post"
    assert token_request["client_id"] == "manual-client"
    assert token_request["client_secret"] == "manual-secret"

    connected_resp = client.get(f"/api/integrations/{integration_id}")
    connected = connected_resp.json()
    assert connected["oauth_connected"] is True
    assert connected["oauth_client_source"] == "manual"
    assert connected["oauth_client_id"] == "manual-client"
    assert connected["oauth_has_client_secret"] is True
    assert connected["tools_count"] == 2
    assert connected["last_status"] == "connected"
    assert "access-1" not in connected_resp.text
    assert "refresh-1" not in connected_resp.text
    assert "manual-secret" not in connected_resp.text

    # تعديل الاسم وحده لا يمس الرموز ولا بيانات العميل.
    renamed_resp = client.patch(
        f"/api/integrations/{integration_id}",
        json={"name": "Google Drive — حساب العمل", "description": "وصف محدث."},
    )
    assert renamed_resp.status_code == 200, renamed_resp.text
    renamed = renamed_resp.json()
    assert renamed["name"] == "Google Drive — حساب العمل"
    assert renamed["oauth_connected"] is True
    assert renamed["oauth_has_refresh_token"] is True
    assert renamed["oauth_client_id"] == "manual-client"
    assert renamed["oauth_has_client_secret"] is True
    assert renamed["tools_count"] == 2
    assert renamed["last_status"] == "connected"

    # تغيير Client Secret يبطل الرموز والأدوات المكتشفة ويطلب إعادة الربط.
    secret_changed = client.patch(
        f"/api/integrations/{integration_id}",
        json={
            "oauth_client_id": "manual-client",
            "oauth_client_secret": "brand-new-secret",
        },
    ).json()
    assert secret_changed["oauth_connected"] is False
    assert secret_changed["oauth_has_refresh_token"] is False
    assert secret_changed["oauth_has_client_secret"] is True
    assert secret_changed["oauth_client_source"] == "manual"
    assert secret_changed["tools_count"] == 0
    assert secret_changed["last_status"] == "untested"

    # مسح السر مع الإبقاء على Client ID.
    secret_cleared = client.patch(
        f"/api/integrations/{integration_id}",
        json={"oauth_client_id": "manual-client", "clear_oauth_client_secret": True},
    ).json()
    assert secret_cleared["oauth_has_client_secret"] is False
    assert secret_cleared["oauth_client_id"] == "manual-client"
    assert secret_cleared["oauth_client_source"] == "manual"

    # تغيير عنوان الخادم مع عميل يدوي يبقي بيانات العميل ويمسح الرموز والبيانات القديمة.
    client.patch(
        f"/api/integrations/{integration_id}",
        json={
            "oauth_client_id": "manual-client",
            "oauth_client_secret": "brand-new-secret",
        },
    )
    # إعادة الربط بنجاح بالسر الجديد لتوليد رموز جديدة قبل تغيير العنوان.
    server.registered_clients["manual-client"]["secret"] = "brand-new-secret"
    _connect_via_browser(client, integration_id)
    assert client.get(f"/api/integrations/{integration_id}").json()["oauth_connected"] is True

    endpoint_changed = client.patch(
        f"/api/integrations/{integration_id}",
        json={"endpoint": f"{server.base}/other-mcp"},
    ).json()
    assert endpoint_changed["oauth_connected"] is False
    assert endpoint_changed["oauth_has_refresh_token"] is False
    assert endpoint_changed["oauth_client_id"] == "manual-client"
    assert endpoint_changed["oauth_client_source"] == "manual"
    assert endpoint_changed["oauth_has_client_secret"] is True
    assert endpoint_changed["tools_count"] == 0
    assert endpoint_changed["last_status"] == "untested"

    # تغيير طريقة المصادقة بعيداً عن OAuth يمسح كل إعدادات OAuth.
    switched = client.patch(
        f"/api/integrations/{integration_id}",
        json={"auth_type": "none"},
    ).json()
    assert switched["auth_type"] == "none"
    assert switched["oauth_connected"] is False
    assert switched["oauth_has_refresh_token"] is False
    assert switched["oauth_client_id"] == ""
    assert switched["oauth_client_source"] == ""
    assert switched["oauth_has_client_secret"] is False


def test_oauth_manual_basic_auth_browser_denial_invalid_state_and_cancel(client, fake_oauth_server):
    server = fake_oauth_server
    server.allow_dcr = False
    server.auth_methods = ["client_secret_basic"]

    created = _create_oauth_integration(
        client,
        server.mcp_url,
        oauth_client_id=server.manual_client_id,
        oauth_client_secret=server.manual_client_secret,
        enabled=True,
    )
    integration_id = created["id"]

    started, html = _connect_via_browser(client, integration_id)
    assert "تم ربط الحساب" in html
    assert len(server.token_requests) == 1
    token_request = server.token_requests[0]
    assert token_request["auth_method"] == "client_secret_basic"
    assert token_request["authorization"].startswith("Basic ")
    decoded = base64.b64decode(token_request["authorization"][6:]).decode("utf-8")
    assert decoded == "manual-client:manual-secret"
    assert "client_secret" not in token_request["form"]
    assert not token_request["form"].get("client_id")
    assert client.get(f"/api/integrations/{integration_id}").json()["oauth_connected"] is True

    # رفض التفويض من المزوّد: تفشل المحاولة الجديدة وتبقى الرموز السابقة سليمة.
    denied = _start_flow(client, integration_id, return_origin="https://evil.example")
    redirect_uri = denied["redirect_uri"]
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=10.0) as http:
        response = http.get(
            redirect_uri,
            params={"error": "access_denied", "error_description": "User denied", "state": denied["state"]},
        )
    assert response.status_code == 200
    assert "تعذّر ربط الحساب" in response.text
    assert "رفض" in response.text
    assert "evil.example" not in response.text
    denied_status = client.get(
        f"/api/integrations/{integration_id}/oauth/status",
        params={"state": denied["state"]},
    ).json()
    assert denied_status["status"] == "error"
    assert "رفض" in denied_status["message"]
    still_connected = client.get(f"/api/integrations/{integration_id}").json()
    assert still_connected["oauth_connected"] is True
    assert still_connected["tools_count"] == 2

    # state غير معروف في الـ callback يُرفض دون تبادل أي رمز.
    forged_flow = _start_flow(client, integration_id)
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=10.0) as http:
        bad_callback = http.get(
            forged_flow["redirect_uri"],
            params={"code": "forged-code", "state": "unknown-state"},
        )
    assert bad_callback.status_code == 400
    assert "غير صالح" in bad_callback.text
    assert len(server.token_requests) == 1

    # إلغاء محاولة معلّقة يغلق خادم callback ويحدّث الحالة.
    pending = _start_flow(client, integration_id)
    cancel_resp = client.post(f"/api/integrations/{integration_id}/oauth/cancel")
    assert cancel_resp.status_code == 200
    cancelled = cancel_resp.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["state"] == pending["state"]
    status = client.get(
        f"/api/integrations/{integration_id}/oauth/status",
        params={"state": pending["state"]},
    ).json()
    assert status["status"] == "cancelled"
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=2.0) as http:
        with pytest.raises(httpx.HTTPError):
            http.get(pending["redirect_uri"], params={"state": pending["state"], "code": "x"})
    # الإلغاء لا يفصل الحساب المرتبط مسبقاً.
    assert client.get(f"/api/integrations/{integration_id}").json()["oauth_connected"] is True


def test_oauth_dcr_credentials_invalidated_when_endpoint_changes(client, fake_oauth_server):
    server = fake_oauth_server
    created = _create_oauth_integration(client, server.mcp_url)
    integration_id = created["id"]
    _connect_via_browser(client, integration_id)
    connected = client.get(f"/api/integrations/{integration_id}").json()
    assert connected["oauth_connected"] is True
    assert connected["oauth_client_source"] == "dynamic"
    assert connected["tools_count"] == 2

    changed = client.patch(
        f"/api/integrations/{integration_id}",
        json={"endpoint": f"{server.base}/mcp-v2"},
    )
    assert changed.status_code == 200, changed.text
    data = changed.json()
    assert data["endpoint"] == f"{server.base}/mcp-v2"
    assert data["oauth_connected"] is False
    assert data["oauth_has_refresh_token"] is False
    assert data["oauth_client_id"] == ""
    assert data["oauth_client_source"] == ""
    assert data["oauth_has_client_secret"] is False
    assert data["tools_count"] == 0
    assert data["last_status"] == "untested"


def test_oauth_probe_failure_keeps_tokens_and_reports_error(client, fake_oauth_server, monkeypatch):
    from backend.app.integrations import oauth as oauth_module

    monkeypatch.setattr(oauth_module.webbrowser, "open", lambda *args, **kwargs: False)
    server = fake_oauth_server
    server.tools_fail = True
    created = _create_oauth_integration(client, server.mcp_url)
    integration_id = created["id"]

    started_payload = client.post(
        f"/api/integrations/{integration_id}/oauth/start",
        json={"open_browser": True, "return_origin": "http://127.0.0.1:5173"},
    )
    assert started_payload.status_code == 200, started_payload.text
    started = started_payload.json()
    assert started["browser_opened"] is False
    _, html, _ = _visit_authorization(started["authorization_url"])
    assert "تعذّر ربط الحساب" in html
    assert "تم ربط الحساب" in html
    assert "تعذّر اختبار خادم MCP" in html

    status = client.get(
        f"/api/integrations/{integration_id}/oauth/status",
        params={"state": started["state"]},
    ).json()
    assert status["status"] == "error"
    assert "تم ربط الحساب" in status["message"]
    assert "تعذّر اختبار خادم MCP" in status["message"]

    stored_resp = client.get(f"/api/integrations/{integration_id}")
    stored = stored_resp.json()
    assert stored["oauth_connected"] is True
    assert stored["oauth_has_refresh_token"] is True
    assert stored["enabled"] is True
    assert stored["last_status"] == "error"
    assert stored["last_error"]
    assert stored["tools_count"] == 0
    assert "access-1" not in stored_resp.text
    assert "refresh-1" not in stored_resp.text

    # بعد إصلاح الخادم يعمل اختبار الاتصال بالرموز المحفوظة دون إعادة ربط.
    server.tools_fail = False
    retested = client.post(f"/api/integrations/{integration_id}/test")
    assert retested.status_code == 200
    retest_data = retested.json()
    assert retest_data["ok"] is True
    assert retest_data["tools_count"] == 2
    assert client.get(f"/api/integrations/{integration_id}").json()["last_status"] == "connected"


def test_oauth_token_refresh_on_401_rotation_and_refresh_failures(client, fake_oauth_server):
    from backend.app.integrations.clients import IntegrationError, call_mcp_tool
    from backend.app.integrations.oauth import get_valid_access_token
    from backend.app.integrations.store import get_integration, update_integration_oauth

    server = fake_oauth_server
    created = _create_oauth_integration(client, server.mcp_url)
    integration_id = created["id"]
    _connect_via_browser(client, integration_id)
    assert len(server.token_requests) == 1

    # استدعاء أداة عادي باستخدام رمز الوصول الأول.
    stored = get_integration(integration_id)
    assert stored is not None
    assert stored.oauth_access_token == "access-1"
    assert stored.oauth_refresh_token == "refresh-1"
    result = call_mcp_tool(stored, "drive.search", {"query": "تقرير سنوي"})
    assert result["ok"] is True
    assert result["tool"] == "drive.search"
    assert result["arguments"] == {"query": "تقرير سنوي"}
    authorized = [item for item in server.mcp_requests if item["authorized"]]
    assert authorized[-1]["authorization"] == "Bearer access-1"

    # رفض رمز الوصول (401) يدفع العميل لتجديد الرمز مرة واحدة وإعادة المحاولة بنجاح.
    server.rejected_access_tokens.add("access-1")
    retried = call_mcp_tool(stored, "drive.search", {"query": "بعد التجديد"})
    assert retried["ok"] is True
    assert retried["arguments"] == {"query": "بعد التجديد"}
    assert len(server.token_requests) == 2
    refresh_request = server.token_requests[1]
    assert refresh_request["form"]["grant_type"] == "refresh_token"
    assert refresh_request["form"]["refresh_token"] == "refresh-1"
    assert refresh_request["form"]["resource"] == server.mcp_url
    assert refresh_request["auth_method"] == "client_secret_post"
    assert refresh_request["client_id"] == "dcr-client"
    assert refresh_request["client_secret"] == "dcr-secret"
    after_refresh = get_integration(integration_id)
    assert after_refresh is not None
    assert after_refresh.oauth_access_token == "access-2"
    assert after_refresh.oauth_refresh_token == "refresh-2"
    assert after_refresh.oauth_access_token == "access-2"
    assert server.mcp_requests[-1]["authorization"] == "Bearer access-2"
    # رمز التجديد القديم استُهلك ولم يعد صالحاً لدى المزوّد.
    assert "refresh-1" not in server.refresh_tokens

    # التجديد الاستباقي قبل انتهاء الصلاحية.
    update_integration_oauth(integration_id, oauth_token_expires_at="2000-01-01T00:00:00.000Z")
    proactive_token = get_valid_access_token(get_integration(integration_id))
    assert proactive_token == "access-3"
    proactive = get_integration(integration_id)
    assert proactive is not None
    assert proactive.oauth_refresh_token == "refresh-3"
    assert len(server.token_requests) == 3
    assert server.token_requests[2]["form"]["grant_type"] == "refresh_token"
    assert server.token_requests[2]["form"]["refresh_token"] == "refresh-2"

    # فشل مؤقت (503) لا يمسح الرموز ويسمح بإعادة المحاولة لاحقاً.
    server.token_mode = "transient_error"
    update_integration_oauth(integration_id, oauth_token_expires_at="2000-01-01T00:00:00.000Z")
    with pytest.raises(IntegrationError) as transient:
        get_valid_access_token(get_integration(integration_id))
    assert "خادم التفويض" in transient.value.message
    kept = get_integration(integration_id)
    assert kept is not None
    assert kept.oauth_access_token == "access-3"
    assert kept.oauth_refresh_token == "refresh-3"
    assert kept.oauth_access_token is not None

    server.token_mode = "ok"
    recovered_token = get_valid_access_token(get_integration(integration_id))
    assert recovered_token == "access-4"
    recovered = get_integration(integration_id)
    assert recovered is not None
    assert recovered.oauth_refresh_token == "refresh-4"

    # فشل دائم (invalid_grant) يمسح الرموز ويعطّل التكامل ويطلب إعادة الربط.
    server.token_mode = "invalid_grant"
    update_integration_oauth(integration_id, oauth_token_expires_at="2000-01-01T00:00:00.000Z")
    with pytest.raises(IntegrationError) as terminal:
        get_valid_access_token(get_integration(integration_id))
    assert "أعد الربط" in terminal.value.message
    cleared = get_integration(integration_id)
    assert cleared is not None
    assert cleared.oauth_access_token is None
    assert cleared.oauth_refresh_token is None
    assert cleared.oauth_token_expires_at is None
    assert cleared.enabled is False
    assert cleared.last_status == "error"
    assert "أعد الربط" in cleared.last_error
    public = client.get(f"/api/integrations/{integration_id}").json()
    assert public["oauth_connected"] is False
    assert public["enabled"] is False
    assert runtime not in {tool["name"] for tool in client.get("/api/tools").json()} if (
        runtime := f"ext_{integration_id}_drive_search"
    ) else True

    with pytest.raises(IntegrationError) as unlinked:
        get_valid_access_token(cleared)
    assert "لم يُربط حساب OAuth" in unlinked.value.message


def test_oauth_header_metadata_fallback_google_params_and_validation(client, fake_oauth_server):
    from backend.app.integrations.oauth import (
        OAuthMetadata,
        _build_authorization_url,
        _pkce_challenge,
        discover_oauth_metadata,
        sanitize_return_origin,
    )

    server = fake_oauth_server
    server.protected_metadata_mode = "header"
    meta = discover_oauth_metadata(server.mcp_url)
    assert meta.resource == server.mcp_url
    assert meta.issuer == server.base
    assert meta.authorization_endpoint == f"{server.base}/authorize"
    assert meta.token_endpoint == f"{server.base}/token"
    assert meta.registration_endpoint == f"{server.base}/register"
    assert meta.scopes == ("drive.file",)
    assert meta.token_endpoint_auth_methods == ("client_secret_post",)
    unauthorized = [item for item in server.mcp_requests if not item["authorized"]]
    assert len(unauthorized) == 1
    assert unauthorized[0]["method"] == "initialize"

    # معاملات Google الخاصة بالحصول على refresh_token وPKCE.
    google_meta = OAuthMetadata(
        resource="https://drivemcp.googleapis.com/mcp/v1self",
        issuer="https://accounts.google.com/",
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        revocation_endpoint="https://oauth2.googleapis.com/revoke",
        scopes=("drive", "drive.readonly", "drive.file"),
        token_endpoint_auth_methods=("client_secret_post", "client_secret_basic"),
    )
    google_url = _build_authorization_url(
        google_meta,
        client_id="desktop-client-id",
        redirect_uri="http://127.0.0.1:4567/callback",
        state="state-123",
        code_challenge="challenge-123",
        scope="drive drive.readonly drive.file",
        resource=google_meta.resource,
    )
    google_query = _flatten_query(urlsplit(google_url).query)
    assert google_url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert google_query["access_type"] == "offline"
    assert google_query["prompt"] == "consent"
    assert google_query["response_type"] == "code"
    assert google_query["client_id"] == "desktop-client-id"
    assert google_query["redirect_uri"] == "http://127.0.0.1:4567/callback"
    assert google_query["state"] == "state-123"
    assert google_query["code_challenge"] == "challenge-123"
    assert google_query["code_challenge_method"] == "S256"
    assert google_query["scope"] == "drive drive.readonly drive.file"
    assert google_query["resource"] == google_meta.resource
    # متجه اختبار RFC 7636.
    assert (
        _pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )

    # تقييد عنوان العودة إلى loopback أو أصول CORS المحلية فقط.
    assert sanitize_return_origin("http://127.0.0.1:8000/anything") == "http://127.0.0.1:8000"
    assert sanitize_return_origin("http://localhost:5173") == "http://localhost:5173"
    assert sanitize_return_origin("https://evil.example") == ""
    assert sanitize_return_origin("javascript:alert(1)") == ""
    assert sanitize_return_origin("http://user:pass@127.0.0.1:8000") == ""
    assert sanitize_return_origin("") == ""

    # تحقق إنشاء/تعديل التكاملات.
    rest_oauth = client.post(
        "/api/integrations",
        json={
            "name": "واجهة REST",
            "kind": "rest",
            "endpoint": "https://api.example.com/items",
            "auth_type": "oauth",
            "rest_method": "GET",
            "tool_name": "list_items",
            "tool_description": "تسرد العناصر من خدمة خارجية.",
            "input_schema": {"type": "object", "properties": {}},
        },
    )
    assert rest_oauth.status_code == 422
    assert "MCP فقط" in rest_oauth.json()["detail"]

    orphan_secret = client.post(
        "/api/integrations",
        json=_oauth_payload(server.mcp_url, oauth_client_secret="only-a-secret"),
    )
    assert orphan_secret.status_code == 422
    assert "Client ID" in orphan_secret.json()["detail"]

    rest_created = client.post(
        "/api/integrations",
        json={
            "name": "واجهة REST",
            "kind": "rest",
            "endpoint": "https://api.example.com/items",
            "auth_type": "none",
            "rest_method": "GET",
            "tool_name": "list_items",
            "tool_description": "تسرد العناصر من خدمة خارجية.",
            "input_schema": {"type": "object", "properties": {}},
        },
    )
    assert rest_created.status_code == 201, rest_created.text
    rest_updated = client.patch(
        f"/api/integrations/{rest_created.json()['id']}",
        json={"auth_type": "oauth"},
    )
    assert rest_updated.status_code == 422
    assert "MCP فقط" in rest_updated.json()["detail"]

    # بدون DCR وبدون بيانات عميل يدوية: رسالة عربية واضحة.
    server.allow_dcr = False
    no_dcr = _create_oauth_integration(client, server.mcp_url)
    no_dcr_start = _start_flow(client, no_dcr["id"], expect_status=422)
    assert "DCR" in no_dcr_start["detail"]
    assert "Client ID" in no_dcr_start["detail"]

    # خادم يتطلب سر عميل ولا يوجد سر محفوظ.
    server.auth_methods = ["client_secret_post"]
    missing_secret = _create_oauth_integration(
        client,
        server.mcp_url,
        oauth_client_id="manual-client",
    )
    missing_secret_start = _start_flow(client, missing_secret["id"], expect_status=422)
    assert "Client Secret" in missing_secret_start["detail"]

    # اختبار الاتصال قبل الربط يفشل برسالة عربية ويُسجَّل الخطأ.
    unlinked_probe = client.post(f"/api/integrations/{no_dcr['id']}/test")
    assert unlinked_probe.status_code == 200
    probe_data = unlinked_probe.json()
    assert probe_data["ok"] is False
    assert "لم يُربط حساب OAuth" in probe_data["message"]
    assert client.get(f"/api/integrations/{no_dcr['id']}").json()["last_status"] == "error"

    # تكامل بلا OAuth لا يقبل بدء الربط أو فصله.
    bearer_created = client.post(
        "/api/integrations",
        json={
            "name": "خادم بمفتاح",
            "kind": "mcp",
            "endpoint": server.mcp_url,
            "auth_type": "bearer",
            "auth_secret": "static-bearer-token",
        },
    )
    assert bearer_created.status_code == 201, bearer_created.text
    bearer_id = bearer_created.json()["id"]
    bearer_start = _start_flow(client, bearer_id, expect_status=422)
    assert "OAuth" in bearer_start["detail"]
    bearer_disconnect = client.post(f"/api/integrations/{bearer_id}/oauth/disconnect")
    assert bearer_disconnect.status_code == 422
    assert "OAuth" in bearer_disconnect.json()["detail"]

    for method, path, body in (
        ("post", "/api/integrations/int_missing/oauth/start", {"open_browser": False}),
        ("get", "/api/integrations/int_missing/oauth/status", None),
        ("post", "/api/integrations/int_missing/oauth/cancel", None),
        ("post", "/api/integrations/int_missing/oauth/disconnect", None),
    ):
        response = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
        assert response.status_code == 404, response.text
