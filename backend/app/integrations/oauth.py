"""ربط حسابات خوادم MCP عبر OAuth 2.1 من المتصفح.

يدعم «وكيل» المسار الهجين:
- التسجيل الديناميكي لعملاء OAuth (DCR) عندما يعلنه خادم التفويض.
- إدخال OAuth Client ID وClient Secret يدوياً للمزوّدين الذين لا يدعمون DCR (مثل Google Drive).

تُستخدم PKCE بطريقة S256 وstate عشوائي، ويستقبل «وكيل» رمز التفويض على خادم محلي
مؤقّت يعمل على 127.0.0.1 بمنفذ عشوائي، ثم يتبادل الرمز ويخزّنه محلياً ويجددّه تلقائياً.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import re
import secrets
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from ..config import get_settings
from .clients import IntegrationError, validate_endpoint_url
from .store import (
    StoredIntegration,
    clear_oauth_tokens,
    get_integration,
    save_oauth_connection,
    update_integration_oauth,
)

logger = logging.getLogger("wakil.integrations.oauth")

FlowStatus = Literal["idle", "pending", "exchanging", "success", "error", "cancelled"]

FLOW_TTL_SECONDS = 600
FLOW_RETENTION_SECONDS = 30 * 60
REFRESH_MARGIN_SECONDS = 60
_SUPPORTED_TOKEN_AUTH_METHODS = ("none", "client_secret_post", "client_secret_basic")
_RESOURCE_METADATA_RE = re.compile(r'resource_metadata\s*=\s*(?:"([^"]+)"|([^\s,]+))', re.IGNORECASE)
_SCOPE_RE = re.compile(r'scope\s*=\s*"([^"]*)"', re.IGNORECASE)


class _TokenRequestError(Exception):
    def __init__(
        self,
        code: str,
        description: str = "",
        *,
        transient: bool = False,
        status_code: int = 0,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.description = description
        self.transient = transient
        self.status_code = status_code


@dataclass(frozen=True)
class OAuthMetadata:
    resource: str
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str = ""
    revocation_endpoint: str = ""
    scopes: tuple[str, ...] = ()
    token_endpoint_auth_methods: tuple[str, ...] = ()


@dataclass
class OAuthFlow:
    state: str
    integration_id: str
    integration_name: str
    code_verifier: str
    redirect_uri: str
    token_endpoint: str
    revocation_endpoint: str
    client_id: str
    client_secret: str | None
    client_source: str
    token_auth_method: str
    resource: str
    scope: str
    return_origin: str
    authorization_url: str
    status: FlowStatus = "pending"
    message: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    server: ThreadingHTTPServer | None = None
    timer: threading.Timer | None = None


@dataclass(frozen=True)
class OAuthStartResult:
    integration_id: str
    state: str
    authorization_url: str
    redirect_uri: str
    expires_in: int
    browser_opened: bool
    status: FlowStatus = "pending"


# ------------------------------ أدوات مساعدة ------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _expires_at_from_now(seconds: float) -> str:
    return (
        (datetime.now(timezone.utc) + timedelta(seconds=seconds))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _is_loopback_host(host: str | None) -> bool:
    value = (host or "").lower()
    return value in ("localhost", "::1", "127.0.0.1") or value.startswith("127.")


def _validate_oauth_url(raw: Any, label: str) -> str:
    value = str(raw or "").strip()
    if not value:
        raise IntegrationError(f"{label} غير موجود في بيانات OAuth.")
    if any(char.isspace() or ord(char) < 32 for char in value):
        raise IntegrationError(f"{label} غير صالح: يحتوي على مسافات أو أسطر جديدة.")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise IntegrationError(f"رقم المنفذ في {label} غير صالح.") from exc
    if parsed.scheme not in ("http", "https") or not parsed.hostname or port == 0:
        raise IntegrationError(f"{label} غير صالح. يجب أن يبدأ بـ https:// (أو http:// لخادم محلي).")
    if parsed.username or parsed.password:
        raise IntegrationError(f"{label} يجب ألا يحتوي على اسم مستخدم أو كلمة مرور.")
    if parsed.scheme == "http" and not _is_loopback_host(parsed.hostname):
        raise IntegrationError(f"{label} يجب أن يستخدم اتصالاً آمناً HTTPS.")
    if parsed.fragment:
        raise IntegrationError(f"{label} يجب ألا يحتوي على جزء fragment.")
    return value


def _new_http_client(*, timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(timeout, connect=8.0),
        follow_redirects=False,
        trust_env=False,
    )


def _get_json(client: httpx.Client, url: str, label: str) -> dict[str, Any]:
    try:
        response = client.get(url, headers={"Accept": "application/json"})
    except httpx.TimeoutException as exc:
        raise IntegrationError(f"انتهت مهلة الاتصال بـ{label}.") from exc
    except httpx.HTTPError as exc:
        raise IntegrationError(f"تعذّر الاتصال بـ{label}. تحقق من العنوان والاتصال بالشبكة.") from exc
    if response.status_code >= 400:
        raise IntegrationError(f"رفض {label} الطلب (HTTP {response.status_code}).")
    try:
        data = response.json()
    except ValueError as exc:
        raise IntegrationError(f"أعاد {label} محتوى غير صالح (ليس JSON).") from exc
    if not isinstance(data, dict):
        raise IntegrationError(f"أعاد {label} بيانات غير متوقعة.")
    return data


def _first_json(
    client: httpx.Client,
    urls: list[str],
    label: str,
) -> tuple[dict[str, Any] | None, IntegrationError | None]:
    last_error: IntegrationError | None = None
    seen: set[str] = set()
    for url in urls:
        if not url or url in seen:
            continue
        seen.add(url)
        try:
            return _get_json(client, url, label), None
        except IntegrationError as exc:
            last_error = exc
    return None, last_error


def _register_dynamic_client(meta: OAuthMetadata, redirect_uri: str) -> dict[str, Any]:
    if not meta.registration_endpoint:
        raise IntegrationError(
            "هذا الخادم لا يدعم التسجيل التلقائي لعملاء OAuth (DCR). أدخل OAuth Client ID "
            "وClient Secret في إعدادات التكامل ثم أعد المحاولة."
        )
    methods = [str(item).lower() for item in meta.token_endpoint_auth_methods if item]
    if not methods:
        requested_method = "none"
    elif "none" in methods:
        requested_method = "none"
    elif "client_secret_post" in methods:
        requested_method = "client_secret_post"
    elif "client_secret_basic" in methods:
        requested_method = "client_secret_basic"
    else:
        raise IntegrationError("خادم التفويض لا يدعم أي طريقة مصادقة للعملاء يفهمها «وكيل».")
    payload: dict[str, Any] = {
        "client_name": "Wakil",
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": requested_method,
    }
    if meta.scopes:
        payload["scope"] = " ".join(meta.scopes)
    try:
        with _new_http_client(timeout=15.0) as client:
            response = client.post(
                meta.registration_endpoint,
                json=payload,
                headers={"Accept": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise IntegrationError("انتهت مهلة الاتصال بخادم MCP لتسجيل عميل OAuth تلقائياً.") from exc
    except httpx.HTTPError as exc:
        raise IntegrationError(
            "تعذّر الاتصال بخادم MCP لتسجيل عميل OAuth تلقائياً. تحقق من العنوان والاتصال."
        ) from exc
    data: Any = None
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 400 or not isinstance(data, dict):
        code = ""
        description = ""
        if isinstance(data, dict):
            code = str(data.get("error") or "").strip()
            description = str(data.get("error_description") or "").strip()
        detail = f" ({code})" if code else f" (HTTP {response.status_code})"
        if description:
            detail += f": {description[:180]}"
        raise IntegrationError(f"رفض خادم MCP التسجيل التلقائي لعميل OAuth{detail}.")
    client_id = str(data.get("client_id") or "").strip()
    if not client_id:
        raise IntegrationError("لم يُعد التسجيل التلقائي لعميل OAuth معرّف Client ID صالح.")
    raw_secret = data.get("client_secret")
    client_secret = str(raw_secret).strip() if isinstance(raw_secret, str) and raw_secret.strip() else None
    auth_method = str(data.get("token_endpoint_auth_method") or "").strip().lower()
    if auth_method not in _SUPPORTED_TOKEN_AUTH_METHODS:
        # وفق RFC 7591: عند إرجاع سر عميل دون تحديد الطريقة يكون الافتراضي client_secret_basic.
        auth_method = "client_secret_basic" if client_secret else "none"
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "token_endpoint_auth_method": auth_method,
    }


def _choose_manual_auth_method(has_secret: bool, supported: tuple[str, ...]) -> str:
    methods = [str(item).lower() for item in supported if item]
    if not has_secret:
        return "none"
    if not methods or "client_secret_post" in methods:
        return "client_secret_post"
    if "client_secret_basic" in methods:
        return "client_secret_basic"
    return "client_secret_post"


def _validate_discovery(pr_meta: dict[str, Any], endpoint: str, header_scope: str) -> tuple[str, str, tuple[str, ...]]:
    raw_servers = pr_meta.get("authorization_servers")
    if not isinstance(raw_servers, list) or not raw_servers:
        raise IntegrationError("بيانات OAuth للخادم لا تحدد خادم تفويض (authorization_servers).")
    issuer = _validate_oauth_url(raw_servers[0], "خادم التفويض")
    resource = endpoint
    candidate_resource = pr_meta.get("resource")
    if isinstance(candidate_resource, str) and candidate_resource.strip():
        resource = _validate_oauth_url(candidate_resource, "معرّف مورد OAuth")
    scopes: list[str] = []
    raw_scopes = pr_meta.get("scopes_supported")
    if isinstance(raw_scopes, list):
        for item in raw_scopes:
            if isinstance(item, str) and item.strip() and item.strip() not in scopes:
                scopes.append(item.strip())
    if not scopes and header_scope:
        for item in header_scope.split():
            if item and item not in scopes:
                scopes.append(item)
    return resource, issuer, tuple(scopes)


def discover_oauth_metadata(endpoint: str) -> OAuthMetadata:
    """يكتشف بيانات المورد وبيانات خادم التفويض وفق RFC 9728 وRFC 8414."""
    resource_url = validate_endpoint_url(endpoint)
    parsed = urlsplit(resource_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    resource_path = parsed.path.strip("/")
    well_known_urls: list[str] = []
    if resource_path:
        well_known_urls.append(f"{origin}/.well-known/oauth-protected-resource/{resource_path}")
    well_known_urls.append(f"{origin}/.well-known/oauth-protected-resource")

    with _new_http_client(timeout=12.0) as client:
        pr_meta, _ = _first_json(client, well_known_urls, "بيانات OAuth للخادم")
        header_scope = ""
        if pr_meta is None:
            # بعض الخوادم لا تنشر المسار القياسي، بل ترسل resource_metadata في ترويسة 401.
            try:
                probe = client.post(
                    resource_url,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "wakil", "version": "0.1.0"},
                        },
                    },
                )
            except httpx.TimeoutException as exc:
                raise IntegrationError("انتهت مهلة الاتصال بخادم MCP لاكتشاف إعدادات OAuth.") from exc
            except httpx.HTTPError as exc:
                raise IntegrationError(
                    "تعذّر الاتصال بخادم MCP لاكتشاف إعدادات OAuth. تحقق من العنوان والاتصال."
                ) from exc
            www_authenticate = probe.headers.get("www-authenticate", "")
            scope_match = _SCOPE_RE.search(www_authenticate)
            if scope_match:
                header_scope = scope_match.group(1)
            meta_match = _RESOURCE_METADATA_RE.search(www_authenticate)
            if meta_match:
                metadata_url = _validate_oauth_url(
                    meta_match.group(1) or meta_match.group(2), "رابط بيانات OAuth"
                )
                pr_meta = _get_json(client, metadata_url, "بيانات OAuth للخادم")
        if pr_meta is None:
            raise IntegrationError(
                "لم يعثر «وكيل» على بيانات OAuth لخادم MCP. تأكد من أن الخادم يدعم OAuth عبر "
                "المتصفح وأن العنوان صحيح."
            )
        resource, issuer, scopes = _validate_discovery(pr_meta, resource_url, header_scope)

        issuer_parsed = urlsplit(issuer)
        issuer_origin = f"{issuer_parsed.scheme}://{issuer_parsed.netloc}"
        issuer_path = issuer_parsed.path.strip("/")
        as_urls: list[str] = []
        if issuer_path:
            as_urls.append(f"{issuer_origin}/.well-known/oauth-authorization-server/{issuer_path}")
        else:
            as_urls.append(f"{issuer_origin}/.well-known/oauth-authorization-server")
        as_urls.append(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
        if issuer_path:
            as_urls.append(f"{issuer_origin}/.well-known/openid-configuration")

        as_meta, as_error = _first_json(client, as_urls, "بيانات خادم التفويض")
        if as_meta is None:
            detail = f" ({as_error.message})" if as_error else ""
            raise IntegrationError(
                "لم يعثر «وكيل» على بيانات خادم التفويض (Authorization Server Metadata)"
                f"{detail}. تحقق من إعدادات OAuth للخادم."
            )

        authorization_endpoint = _validate_oauth_url(
            as_meta.get("authorization_endpoint"), "عنوان التفويض (authorization_endpoint)"
        )
        token_endpoint = _validate_oauth_url(
            as_meta.get("token_endpoint"), "عنوان الرموز (token_endpoint)"
        )
        registration_endpoint = ""
        if isinstance(as_meta.get("registration_endpoint"), str) and as_meta["registration_endpoint"].strip():
            registration_endpoint = _validate_oauth_url(
                as_meta["registration_endpoint"], "عنوان التسجيل الديناميكي (registration_endpoint)"
            )
        revocation_endpoint = ""
        if isinstance(as_meta.get("revocation_endpoint"), str) and as_meta["revocation_endpoint"].strip():
            revocation_endpoint = _validate_oauth_url(
                as_meta["revocation_endpoint"], "عنوان إبطال الرموز (revocation_endpoint)"
            )
        pkce_methods = as_meta.get("code_challenge_methods_supported")
        if isinstance(pkce_methods, list) and pkce_methods:
            normalized = {str(item).upper() for item in pkce_methods}
            if "S256" not in normalized:
                raise IntegrationError(
                    "خادم التفويض لا يدعم PKCE بطريقة S256 المطلوبة لربط الحساب بأمان."
                )
        raw_auth_methods = as_meta.get("token_endpoint_auth_methods_supported")
        auth_methods: tuple[str, ...] = ()
        if isinstance(raw_auth_methods, list):
            auth_methods = tuple(
                str(item).lower()
                for item in raw_auth_methods
                if isinstance(item, str) and str(item).strip()
            )

    return OAuthMetadata(
        resource=resource,
        issuer=issuer,
        authorization_endpoint=authorization_endpoint,
        token_endpoint=token_endpoint,
        registration_endpoint=registration_endpoint,
        revocation_endpoint=revocation_endpoint,
        scopes=scopes,
        token_endpoint_auth_methods=auth_methods,
    )


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _build_authorization_url(
    meta: OAuthMetadata,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scope: str,
    resource: str,
) -> str:
    params: dict[str, str] = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if scope:
        params["scope"] = scope
    if resource:
        params["resource"] = resource
    # Google لا يعيد refresh_token في الربط الأول إلا مع هذين المعاملين.
    if (urlsplit(meta.authorization_endpoint).hostname or "").lower() == "accounts.google.com":
        params["access_type"] = "offline"
        params["prompt"] = "consent"
    parsed = urlsplit(meta.authorization_endpoint)
    query = parse_qsl(parsed.query, keep_blank_values=True)
    query.extend(params.items())
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


# ------------------------------ طلبات الرموز ------------------------------


def _request_token(
    token_endpoint: str,
    form: dict[str, str],
    *,
    auth_method: str,
    client_id: str,
    client_secret: str | None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    data = dict(form)
    auth: tuple[str, str] | None = None
    method = auth_method if auth_method in _SUPPORTED_TOKEN_AUTH_METHODS else "none"
    if method == "none":
        data["client_id"] = client_id
    elif method == "client_secret_post":
        data["client_id"] = client_id
        if client_secret:
            data["client_secret"] = client_secret
    elif method == "client_secret_basic":
        auth = (client_id, client_secret or "")
    try:
        with _new_http_client(timeout=timeout) as client:
            response = client.post(
                token_endpoint,
                data=data,
                headers={"Accept": "application/json"},
                auth=auth,
            )
    except httpx.TimeoutException as exc:
        raise _TokenRequestError("network", "timeout", transient=True) from exc
    except httpx.HTTPError as exc:
        raise _TokenRequestError("network", "connection", transient=True) from exc
    payload: Any = None
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if response.status_code >= 400 or (isinstance(payload, dict) and payload.get("error")):
        code = "token_error"
        description = ""
        if isinstance(payload, dict):
            code = str(payload.get("error") or code)
            description = str(payload.get("error_description") or "")
        transient = (
            response.status_code >= 500
            or response.status_code == 429
            or code in ("temporarily_unavailable", "server_error")
        )
        raise _TokenRequestError(
            code[:80],
            description[:300],
            transient=transient,
            status_code=response.status_code,
        )
    if not isinstance(payload, dict):
        raise _TokenRequestError("invalid_response", "token response is not JSON")
    return payload


def _parse_token_payload(
    payload: dict[str, Any], *, fallback_scope: str
) -> tuple[str, str | None, str | None, str]:
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token.strip():
        raise IntegrationError("أعاد خادم التفويض استجابة رموز غير صالحة (دون access_token).")
    token_type = str(payload.get("token_type") or "Bearer").strip().lower()
    if token_type != "bearer":
        raise IntegrationError("نوع رمز OAuth الذي أعاده خادم التفويض غير مدعوم (المطلوب Bearer).")
    expires_at: str | None = None
    raw_expires = payload.get("expires_in")
    if raw_expires is not None and not isinstance(raw_expires, bool):
        try:
            seconds = float(raw_expires)
        except (TypeError, ValueError):
            seconds = 0.0
        if seconds > 0:
            expires_at = _expires_at_from_now(seconds)
    raw_refresh = payload.get("refresh_token")
    refresh_token = raw_refresh.strip() if isinstance(raw_refresh, str) and raw_refresh.strip() else None
    raw_scope = payload.get("scope")
    scope = raw_scope.strip() if isinstance(raw_scope, str) and raw_scope.strip() else fallback_scope
    return access_token.strip(), refresh_token, expires_at, scope


def _oauth_error_text(error: _TokenRequestError, *, refresh: bool = False) -> str:
    code = error.code
    description = re.sub(r"\s+", " ", error.description or "").strip()[:180]
    if error.transient or code == "network":
        return "تعذّر الاتصال بخادم التفويض لإكمال ربط الحساب. تحقق من الاتصال بالشبكة ثم أعد المحاولة."
    if code == "access_denied":
        return "تم رفض طلب تسجيل الدخول من مزوّد الخدمة. يمكنك إعادة المحاولة ومنح الصلاحيات."
    if code == "invalid_grant":
        if refresh:
            return "انتهت صلاحية ربط الحساب أو أُلغي من مزوّد الخدمة. أعد الربط من صفحة «التكاملات»."
        return "رفض خادم التفويض رمز التفويض أو انتهت صلاحيته. أعد المحاولة من الزر «ربط الحساب»."
    if code == "invalid_client":
        if refresh:
            return "رفض خادم التفويض بيانات عميل OAuth أثناء التجديد. أعد ربط الحساب أو صحّح Client ID وClient Secret."
        return "رفض خادم التفويض بيانات OAuth Client ID أو Client Secret. تحقق منهما ثم أعد المحاولة."
    if code == "unauthorized_client":
        return "خادم التفويض لا يسمح لهذا العميل باستخدام تدفق OAuth المطلوب."
    if code == "invalid_scope":
        return "رفض خادم التفويض النطاقات المطلوبة (invalid_scope). تحقق من إعدادات الصلاحيات."
    if code == "invalid_response":
        return "أعاد خادم التفويض استجابة رموز غير صالحة. حاول مرة أخرى."
    if code == "invalid_request":
        detail = f": {description}" if description else ""
        return f"رفض خادم التفويض طلب ربط الحساب (invalid_request){detail}."
    detail = f": {description}" if description else ""
    return f"رفض خادم التفويض طلب ربط الحساب ({code}){detail}."


def _exchange_authorization_code(flow: OAuthFlow, code: str) -> tuple[str, str | None, str | None, str]:
    form: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": flow.redirect_uri,
        "code_verifier": flow.code_verifier,
    }
    if flow.resource:
        form["resource"] = flow.resource
    try:
        payload = _request_token(
            flow.token_endpoint,
            form,
            auth_method=flow.token_auth_method,
            client_id=flow.client_id,
            client_secret=flow.client_secret,
            timeout=20.0,
        )
    except _TokenRequestError as exc:
        raise IntegrationError(_oauth_error_text(exc)) from exc
    return _parse_token_payload(payload, fallback_scope=flow.scope)


# ------------------------------ صفحة نتيجة الربط ------------------------------


def _result_page(*, ok: bool, message: str, return_origin: str) -> str:
    title = "تم ربط الحساب" if ok else "تعذّر ربط الحساب"
    accent = "#0f766e" if ok else "#b33b35"
    soft = "#e3f4ef" if ok else "#fbe9e7"
    target = f"{return_origin}/#/integrations" if return_origin else ""
    button = (
        f'<a class="btn" href="{html.escape(target, quote=True)}">العودة إلى «وكيل»</a>'
        if target
        else ""
    )
    script = ""
    if ok and target:
        # نعيد المتصفح إلى صفحة التكاملات في «وكيل» بعد لحظة قصيرة من إظهار النجاح.
        safe_target = json.dumps(target).replace("</", "<\\/")
        script = (
            "<script>setTimeout(function(){window.location.replace("
            + safe_target
            + ");},1600);</script>"
        )
    safe_title = html.escape(title)
    safe_message = html.escape(message)
    return f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>وكيل — {safe_title}</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    padding: 24px; background: #f7f3ea; color: #17211d;
    font-family: "Segoe UI", Tahoma, Arial, sans-serif;
  }}
  main {{
    width: min(560px, 100%); padding: 30px 28px; text-align: center;
    background: #fffdf8; border: 1px solid #e6dfd2; border-radius: 22px;
    box-shadow: 0 16px 44px rgba(16, 36, 31, 0.08);
  }}
  .icon {{
    width: 58px; height: 58px; margin: 0 auto 14px; display: grid; place-items: center;
    border-radius: 18px; background: {soft}; color: {accent}; font-size: 30px; font-weight: 700;
  }}
  h1 {{ margin: 0 0 10px; font-size: 21px; color: {accent}; }}
  p {{ margin: 0; font-size: 14px; line-height: 1.9; color: #3d4a44; }}
  .btn {{
    display: inline-block; margin-top: 20px; padding: 10px 20px; border-radius: 12px;
    background: #0f766e; color: #fff; text-decoration: none; font-weight: 700; font-size: 14px;
  }}
  .brand {{ margin-top: 18px; font-size: 12px; color: #8a948f; }}
</style>
</head>
<body>
<main>
  <div class="icon" aria-hidden="true">{"✓" if ok else "!"}</div>
  <h1>{safe_title}</h1>
  <p>{safe_message}</p>
  {button}
  <div class="brand">وكيل — منصة الوكلاء العربية</div>
</main>
{script}
</body>
</html>"""


# ------------------------------ مدير التدفقات ------------------------------


class _OAuthManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._flows: dict[str, OAuthFlow] = {}

    # --- إدارة الحالة ---
    def _prune_locked(self) -> None:
        cutoff = time.time() - FLOW_RETENTION_SECONDS
        stale = [
            state
            for state, flow in self._flows.items()
            if flow.status not in ("pending", "exchanging") and flow.updated_at < cutoff
        ]
        for state in stale:
            self._flows.pop(state, None)

    def _cancel_timer_locked(self, flow: OAuthFlow) -> None:
        if flow.timer is not None:
            flow.timer.cancel()
            flow.timer = None

    def _detach_server_locked(self, flow: OAuthFlow) -> ThreadingHTTPServer | None:
        server = flow.server
        flow.server = None
        return server

    @staticmethod
    def _stop_server(server: ThreadingHTTPServer | None) -> None:
        if server is None:
            return
        def close() -> None:
            try:
                server.shutdown()
            except Exception:
                logger.debug("OAuth callback server shutdown failed", exc_info=True)
            try:
                server.server_close()
            except Exception:
                logger.debug("OAuth callback server close failed", exc_info=True)
        # الإغلاق في خيط منفصل حتى لا يحجب استجابة callback أو طلب الإلغاء.
        threading.Thread(target=close, daemon=True, name="wakil-oauth-close").start()

    def _expire_flow(self, state: str) -> None:
        server: ThreadingHTTPServer | None = None
        with self._lock:
            flow = self._flows.get(state)
            if flow is None or flow.status != "pending":
                return
            flow.status = "error"
            flow.message = "انتهت مهلة تسجيل الدخول عبر المتصفح. أعد المحاولة من زر «ربط الحساب»."
            flow.updated_at = time.time()
            self._cancel_timer_locked(flow)
            server = self._detach_server_locked(flow)
        self._stop_server(server)

    def add_flow(self, flow: OAuthFlow) -> None:
        stale_servers: list[ThreadingHTTPServer | None] = []
        with self._lock:
            self._prune_locked()
            # محاولة ربط جديدة للتكامل نفسه تُلغي أي محاولة سابقة ما تزال معلّقة.
            for existing in list(self._flows.values()):
                if existing.integration_id == flow.integration_id and existing.status == "pending":
                    existing.status = "cancelled"
                    existing.message = "بدأت محاولة ربط أحدث، لذا أُلغيت هذه المحاولة."
                    existing.updated_at = time.time()
                    self._cancel_timer_locked(existing)
                    stale_servers.append(self._detach_server_locked(existing))
            self._flows[flow.state] = flow
            timer = threading.Timer(FLOW_TTL_SECONDS, self._expire_flow, args=(flow.state,))
            timer.daemon = True
            flow.timer = timer
            timer.start()
        for server in stale_servers:
            self._stop_server(server)

    def get_flow(self, state: str) -> OAuthFlow | None:
        with self._lock:
            return self._flows.get(state)

    def begin_exchange(self, state: str) -> bool:
        with self._lock:
            flow = self._flows.get(state)
            if flow is None or flow.status != "pending":
                return False
            flow.status = "exchanging"
            flow.message = "جارٍ تبادل رمز التفويض واكتشاف أدوات الخادم…"
            flow.updated_at = time.time()
            return True

    def finish_flow(self, state: str, status: FlowStatus, message: str) -> OAuthFlow | None:
        server: ThreadingHTTPServer | None = None
        with self._lock:
            flow = self._flows.get(state)
            if flow is None:
                return None
            flow.status = status
            flow.message = message
            flow.updated_at = time.time()
            self._cancel_timer_locked(flow)
            server = self._detach_server_locked(flow)
        self._stop_server(server)
        return flow

    def active_flow(self, integration_id: str) -> OAuthFlow | None:
        with self._lock:
            candidates = [
                flow
                for flow in self._flows.values()
                if flow.integration_id == integration_id and flow.status in ("pending", "exchanging")
            ]
        if not candidates:
            return None
        return max(candidates, key=lambda flow: flow.updated_at)

    def cancel_pending(self, integration_id: str) -> OAuthFlow | None:
        servers: list[ThreadingHTTPServer | None] = []
        cancelled: OAuthFlow | None = None
        with self._lock:
            for flow in self._flows.values():
                if flow.integration_id == integration_id and flow.status in ("pending", "exchanging"):
                    flow.status = "cancelled"
                    flow.message = "أُلغي ربط الحساب عبر المتصفح. يمكنك بدء محاولة جديدة في أي وقت."
                    flow.updated_at = time.time()
                    self._cancel_timer_locked(flow)
                    servers.append(self._detach_server_locked(flow))
                    cancelled = flow
        for server in servers:
            self._stop_server(server)
        return cancelled

    def cancel_all_flows(self, integration_id: str) -> None:
        servers: list[ThreadingHTTPServer | None] = []
        with self._lock:
            for flow in self._flows.values():
                if flow.integration_id == integration_id and flow.status in ("pending", "exchanging"):
                    flow.status = "cancelled"
                    flow.message = "أُلغي ربط الحساب لأن إعدادات التكامل تغيّرت."
                    flow.updated_at = time.time()
                    self._cancel_timer_locked(flow)
                    servers.append(self._detach_server_locked(flow))
        for server in servers:
            self._stop_server(server)

    def latest_terminal(self, integration_id: str) -> OAuthFlow | None:
        with self._lock:
            self._prune_locked()
            candidates = [
                flow
                for flow in self._flows.values()
                if flow.integration_id == integration_id
            ]
        if not candidates:
            return None
        return max(candidates, key=lambda flow: flow.updated_at)


_manager = _OAuthManager()


# ------------------------------ خادم استقبال callback ------------------------------


def _start_callback_server() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OAuthCallbackHandler)
    server.daemon_threads = True
    setattr(server, "oauth_manager", _manager)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.15},
        daemon=True,
        name=f"wakil-oauth-callback-{server.server_address[1]}",
    )
    thread.start()
    return server


def _stop_server_now(server: ThreadingHTTPServer) -> None:
    try:
        server.shutdown()
    except Exception:
        pass
    try:
        server.server_close()
    except Exception:
        pass


def _callback_error_message(error: str, description: str) -> str:
    if error == "access_denied":
        return "تم رفض طلب تسجيل الدخول من مزوّد الخدمة. يمكنك إعادة المحاولة ومنح الصلاحيات."
    detail = re.sub(r"\s+", " ", description or "").strip()[:180]
    if detail:
        return f"رفض مزوّد الخدمة طلب الربط ({html.escape(error[:80])}): {html.escape(detail)}"
    return f"رفض مزوّد الخدمة طلب الربط ({html.escape(error[:80])})."


class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    server_version = "WakilOAuth/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - توقيع المكتبة
        logger.debug("oauth callback: " + format, *args)

    def _send_html(self, status_code: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def _respond_result(self, *, ok: bool, message: str, return_origin: str, status_code: int = 200) -> None:
        self._send_html(
            status_code,
            _result_page(ok=ok, message=message, return_origin=return_origin),
        )

    def do_GET(self) -> None:  # noqa: N802 - اسم método في المكتبة
        parsed = urlsplit(self.path)
        if parsed.path.rstrip("/") != "/callback":
            self._respond_result(
                ok=False,
                message="المسار المطلوب غير موجود. ابدأ ربط الحساب من صفحة «التكاملات» في «وكيل».",
                return_origin="",
                status_code=404,
            )
            return
        params = parse_qs(parsed.query, keep_blank_values=True)
        state = (params.get("state") or [""])[0].strip()
        manager: _OAuthManager = getattr(self.server, "oauth_manager", _manager)
        flow = manager.get_flow(state) if state else None
        if flow is None:
            self._respond_result(
                ok=False,
                message=(
                    "طلب تسجيل الدخول غير صالح أو انتهت صلاحيته. أعد المحاولة من صفحة «التكاملات» "
                    "بالضغط على «ربط الحساب»."
                ),
                return_origin="",
                status_code=400,
            )
            return

        return_origin = flow.return_origin
        if flow.status != "pending":
            # إعادة تحميل صفحة الـ callback بعد اكتمال المحاولة تعرض النتيجة نفسها دون تكرار التبادل.
            ok = flow.status == "success"
            message = flow.message or (
                "تم ربط الحساب." if ok else "لم يكتمل ربط الحساب. أعد المحاولة من «وكيل»."
            )
            self._respond_result(ok=ok, message=message, return_origin=return_origin)
            return

        error = (params.get("error") or [""])[0].strip()
        if error:
            message = _callback_error_message(error, (params.get("error_description") or [""])[0])
            manager.finish_flow(state, "error", message)
            self._respond_result(ok=False, message=message, return_origin=return_origin)
            return

        code = (params.get("code") or [""])[0].strip()
        if not code:
            message = "لم يُعد مزوّد الخدمة رمز التفويض المطلوب. أعد المحاولة من «وكيل»."
            manager.finish_flow(state, "error", message)
            self._respond_result(ok=False, message=message, return_origin=return_origin)
            return

        if not manager.begin_exchange(state):
            current = manager.get_flow(state)
            ok = bool(current and current.status == "success")
            message = (current.message if current else "") or "طلب تسجيل الدخول قيد المعالجة."
            self._respond_result(ok=ok, message=message, return_origin=return_origin)
            return

        status, message = _complete_oauth_flow(flow, code)
        self._respond_result(ok=status == "success", message=message, return_origin=return_origin)


# ------------------------------ بدء التدفق وإكماله ------------------------------


def _sanitize_return_origin(raw: str | None) -> str:
    if not raw:
        return ""
    value = raw.strip()
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    host = parsed.hostname.lower()
    allowed = (
        _is_loopback_host(host)
        or parsed.scheme in ("http", "https")
        and f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        in {origin.rstrip("/") for origin in get_settings().cors_origin_list}
    )
    if not allowed:
        return ""
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return origin.rstrip("/")


def sanitize_return_origin(raw: str | None) -> str:
    """يقبل فقط أصل الواجهة المحلية أو الأصول المسموحة في CORS كي لا يتحول callback لإعادة توجيه مفتوحة."""
    return _sanitize_return_origin(raw)


def _build_flow_result(flow: OAuthFlow) -> OAuthStartResult:
    return OAuthStartResult(
        integration_id=flow.integration_id,
        state=flow.state,
        authorization_url=flow.authorization_url,
        redirect_uri=flow.redirect_uri,
        expires_in=FLOW_TTL_SECONDS,
        browser_opened=False,
        status="pending",
    )


def start_oauth(
    integration: StoredIntegration,
    *,
    return_origin: str = "",
    open_browser: bool = True,
) -> OAuthStartResult:
    """يبدأ تدفق OAuth لخادم MCP: اكتشاف، تسجيل عميل عند الحاجة، ثم فتح المتصفح."""
    if integration.kind != "mcp" or integration.auth_type != "oauth":
        raise IntegrationError(
            "ربط الحساب عبر المتصفح متاح فقط لتكاملات MCP التي تستخدم طريقة المصادقة «OAuth»."
        )
    safe_origin = _sanitize_return_origin(return_origin)
    meta = discover_oauth_metadata(integration.endpoint)

    server = _start_callback_server()
    dcr_performed = False
    try:
        redirect_uri = f"http://127.0.0.1:{server.server_address[1]}/callback"
        client_id = integration.oauth_client_id
        client_secret = integration.oauth_client_secret
        client_source = integration.oauth_client_source or ("manual" if client_id else "")
        token_auth_method = integration.oauth_token_endpoint_auth_method or "none"

        if not client_id:
            if not meta.registration_endpoint:
                raise IntegrationError(
                    "هذا الخادم لا يدعم التسجيل التلقائي لعملاء OAuth (DCR). أدخل OAuth Client ID "
                    "وClient Secret في إعدادات التكامل ثم أعد المحاولة."
                )
            registered = _register_dynamic_client(meta, redirect_uri)
            client_id = registered["client_id"]
            client_secret = registered["client_secret"]
            client_source = "dynamic"
            token_auth_method = registered["token_endpoint_auth_method"]
            dcr_performed = True
        elif client_source == "dynamic":
            if token_auth_method not in _SUPPORTED_TOKEN_AUTH_METHODS:
                token_auth_method = "client_secret_basic" if client_secret else "none"
        else:
            client_source = "manual"
            token_auth_method = _choose_manual_auth_method(
                bool(client_secret), meta.token_endpoint_auth_methods
            )
            if (
                not client_secret
                and meta.token_endpoint_auth_methods
                and "none" not in meta.token_endpoint_auth_methods
            ):
                raise IntegrationError(
                    "خادم التفويض يتطلب OAuth Client Secret لهذا العميل. أدخل Client Secret في "
                    "إعدادات التكامل أو استخدم تسجيل العميل التلقائي إن كان مدعوماً."
                )

        if dcr_performed:
            saved = update_integration_oauth(
                integration.id,
                oauth_client_id=client_id,
                oauth_client_secret=client_secret,
                oauth_client_source="dynamic",
                oauth_token_endpoint_auth_method=token_auth_method,
            )
            if saved is None:
                raise IntegrationError("التكامل لم يعد موجوداً.")

        state = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = _pkce_challenge(code_verifier)
        scope = " ".join(meta.scopes)
        authorization_url = _build_authorization_url(
            meta,
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=code_challenge,
            scope=scope,
            resource=meta.resource,
        )
        flow = OAuthFlow(
            state=state,
            integration_id=integration.id,
            integration_name=integration.name,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
            token_endpoint=meta.token_endpoint,
            revocation_endpoint=meta.revocation_endpoint,
            client_id=client_id,
            client_secret=client_secret,
            client_source=client_source,
            token_auth_method=token_auth_method,
            resource=meta.resource,
            scope=scope,
            return_origin=safe_origin,
            authorization_url=authorization_url,
            server=server,
        )
    except Exception:
        _stop_server_now(server)
        raise

    _manager.add_flow(flow)
    browser_opened = False
    if open_browser:
        try:
            browser_opened = bool(webbrowser.open(authorization_url, new=2, autoraise=True))
        except Exception:  # noqa: BLE001 - فشل فتح المتصفح لا يُلغي التدفق؛ تُعرض الرابط في الواجهة
            logger.warning("Could not open system browser for OAuth", exc_info=True)
            browser_opened = False

    result = _build_flow_result(flow)
    return OAuthStartResult(
        integration_id=result.integration_id,
        state=result.state,
        authorization_url=result.authorization_url,
        redirect_uri=result.redirect_uri,
        expires_in=result.expires_in,
        browser_opened=browser_opened,
    )


def _complete_oauth_flow(flow: OAuthFlow, code: str) -> tuple[FlowStatus, str]:
    integration = get_integration(flow.integration_id)
    if integration is None:
        finished = _manager.finish_flow(flow.state, "error", "التكامل لم يعد موجوداً.")
        assert finished is not None
        return "error", finished.message
    try:
        access_token, refresh_token, expires_at, scope = _exchange_authorization_code(flow, code)
        saved = save_oauth_connection(
            flow.integration_id,
            client_id=flow.client_id,
            client_secret=flow.client_secret,
            client_source=flow.client_source,
            token_endpoint_auth_method=flow.token_auth_method,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            scope=scope,
            token_endpoint=flow.token_endpoint,
            revocation_endpoint=flow.revocation_endpoint,
            resource=flow.resource,
        )
        if saved is None:
            raise IntegrationError("التكامل لم يعد موجوداً.")
        # الاستدعاء المتأخر لتفادي الاستيراد الدائري بين الوحدة والخدمة.
        from .service import probe_integration

        probe = probe_integration(flow.integration_id)
        if probe is None:
            raise IntegrationError("تعذّر اختبار التكامل بعد ربط الحساب.")
        if probe.ok:
            if probe.tools_count:
                message = (
                    f"تم ربط الحساب بنجاح وتفعيل التكامل «{flow.integration_name}»، "
                    f"واكتُشفت {probe.tools_count} أداة وأصبحت متاحة للوكلاء."
                )
            else:
                message = (
                    f"تم ربط الحساب بنجاح وتفعيل التكامل «{flow.integration_name}»، "
                    "لكن الخادم لم يعلن عن أي أدوات قابلة للاستدعاء."
                )
            finished = _manager.finish_flow(flow.state, "success", message)
            return "success", (finished.message if finished else message)
        message = f"تم ربط الحساب، لكن تعذّر اختبار خادم MCP: {probe.message}"
        finished = _manager.finish_flow(flow.state, "error", message)
        return "error", (finished.message if finished else message)
    except IntegrationError as exc:
        message = exc.message
    except Exception:  # noqa: BLE001 - أي خطأ غير متوقع يجب أن يظهر كرسالة عربية دون كسر الـ callback
        logger.exception("Unexpected error while completing OAuth flow")
        message = "تعذّر إكمال ربط الحساب عبر OAuth. حاول مرة أخرى من صفحة «التكاملات»."
    finished = _manager.finish_flow(flow.state, "error", message)
    return "error", (finished.message if finished else message)


# ------------------------------ الاستعلام والإلغاء وفك الربط ------------------------------


def _status_view(
    integration_id: str,
    *,
    state: str | None,
    status: FlowStatus,
    message: str = "",
    authorization_url: str | None = None,
) -> dict[str, Any]:
    return {
        "integration_id": integration_id,
        "state": state,
        "status": status,
        "message": message,
        "authorization_url": authorization_url,
    }


def get_oauth_status(integration_id: str, state: str | None = None) -> dict[str, Any]:
    if state:
        flow = _manager.get_flow(state)
        if flow is None or flow.integration_id != integration_id:
            return _status_view(
                integration_id,
                state=state,
                status="error",
                message="انتهت صلاحية جلسة الربط أو أنها غير معروفة. ابدأ الربط من جديد.",
            )
        return _status_view(
            integration_id,
            state=flow.state,
            status=flow.status,
            message=flow.message,
            authorization_url=flow.authorization_url
            if flow.status in ("pending", "exchanging")
            else None,
        )
    active = _manager.active_flow(integration_id)
    if active is None:
        return _status_view(integration_id, state=None, status="idle")
    return _status_view(
        integration_id,
        state=active.state,
        status=active.status,
        message=active.message,
        authorization_url=active.authorization_url,
    )


def cancel_oauth(integration_id: str) -> dict[str, Any]:
    cancelled = _manager.cancel_pending(integration_id)
    if cancelled is None:
        return get_oauth_status(integration_id)
    return _status_view(
        integration_id,
        state=cancelled.state,
        status="cancelled",
        message=cancelled.message,
    )


def cancel_flows_for_integration(integration_id: str) -> None:
    _manager.cancel_all_flows(integration_id)


def _revoke_tokens(integration: StoredIntegration) -> None:
    token = integration.oauth_refresh_token or integration.oauth_access_token
    endpoint = integration.oauth_revocation_endpoint or integration.oauth_token_endpoint
    if not token or not endpoint:
        return
    hint = "refresh_token" if integration.oauth_refresh_token else "access_token"
    data: dict[str, str] = {"token": token, "token_type_hint": hint}
    method = integration.oauth_token_endpoint_auth_method or "none"
    auth: tuple[str, str] | None = None
    if method == "client_secret_basic":
        auth = (integration.oauth_client_id, integration.oauth_client_secret or "")
    else:
        data["client_id"] = integration.oauth_client_id
        if method == "client_secret_post" and integration.oauth_client_secret:
            data["client_secret"] = integration.oauth_client_secret
    try:
        with _new_http_client(timeout=6.0) as client:
            client.post(
                endpoint,
                data=data,
                headers={"Accept": "application/json"},
                auth=auth,
            )
    except Exception:  # noqa: BLE001 - إبطال الرمز لدى المزوّد أفضل جهد ولا يمنع فك الربط محلياً
        logger.info("OAuth token revocation request failed for %s", integration.id, exc_info=True)


def disconnect_oauth(integration_id: str) -> StoredIntegration | None:
    integration = get_integration(integration_id)
    if integration is None:
        return None
    _manager.cancel_all_flows(integration_id)
    _revoke_tokens(integration)
    return clear_oauth_tokens(
        integration_id,
        last_status="untested",
        last_error="",
        enabled=False,
    )


# ------------------------------ الوصول إلى الرموز وتجديدها ------------------------------


_refresh_locks: dict[str, threading.Lock] = {}
_refresh_locks_guard = threading.Lock()


def _refresh_lock(integration_id: str) -> threading.Lock:
    with _refresh_locks_guard:
        lock = _refresh_locks.get(integration_id)
        if lock is None:
            lock = threading.Lock()
            _refresh_locks[integration_id] = lock
        return lock


def _token_expired(expires_at: str | None, *, margin_seconds: int = REFRESH_MARGIN_SECONDS) -> bool:
    if not expires_at:
        return False
    try:
        parsed = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= datetime.now(timezone.utc) + timedelta(seconds=margin_seconds)


def get_valid_access_token(integration: StoredIntegration) -> str:
    """يعيد رمز وصول صالحاً للتكامل، ويجدّده تلقائياً إن انتهت صلاحيته."""
    if integration.auth_type != "oauth":
        raise IntegrationError("هذا التكامل لا يستخدم مصادقة OAuth.")
    access_token = integration.oauth_access_token
    if access_token and not _token_expired(integration.oauth_token_expires_at):
        return access_token
    if integration.oauth_refresh_token:
        return refresh_oauth_token(integration.id, failed_access_token=access_token)
    if access_token and not _token_expired(integration.oauth_token_expires_at, margin_seconds=0):
        return access_token
    if access_token:
        message = "انتهت صلاحية ربط الحساب عبر OAuth ولا يتوفر رمز تجديد. أعد الربط من صفحة «التكاملات»."
        clear_oauth_tokens(
            integration.id,
            last_status="error",
            last_error=message,
            enabled=False,
        )
        raise IntegrationError(message)
    raise IntegrationError(
        "لم يُربط حساب OAuth بهذا التكامل بعد. اضغط «ربط الحساب عبر المتصفح» في صفحة «التكاملات»."
    )


def refresh_oauth_token(integration_id: str, *, failed_access_token: str | None = None) -> str:
    """يجدّد رمز الوصول باستخدام refresh_token، ويعيد الرمز الجديد."""
    with _refresh_lock(integration_id):
        integration = get_integration(integration_id)
        if integration is None:
            raise IntegrationError("التكامل لم يعد موجوداً.")
        if integration.auth_type != "oauth":
            raise IntegrationError("هذا التكامل لا يستخدم مصادقة OAuth.")
        # قد يكون خيط آخر جدّد الرمز للتو بينما كان الطلب الفاشل يستخدم الرمز القديم.
        if failed_access_token is not None:
            current = integration.oauth_access_token
            if (
                current
                and current != failed_access_token
                and not _token_expired(integration.oauth_token_expires_at, margin_seconds=5)
            ):
                return current
        if not integration.oauth_refresh_token:
            message = "انتهت صلاحية ربط الحساب عبر OAuth ولا يتوفر رمز تجديد. أعد الربط من صفحة «التكاملات»."
            if not integration.oauth_access_token or _token_expired(
                integration.oauth_token_expires_at, margin_seconds=0
            ):
                clear_oauth_tokens(
                    integration_id,
                    last_status="error",
                    last_error=message,
                    enabled=False,
                )
            raise IntegrationError(message)
        if not integration.oauth_token_endpoint or not integration.oauth_client_id:
            message = "بيانات خادم التفويض غير مكتملة. أعد ربط الحساب عبر المتصفح من صفحة «التكاملات»."
            clear_oauth_tokens(
                integration_id,
                last_status="error",
                last_error=message,
                enabled=False,
            )
            raise IntegrationError(message)

        form: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": integration.oauth_refresh_token,
        }
        if integration.oauth_resource:
            form["resource"] = integration.oauth_resource
        try:
            payload = _request_token(
                integration.oauth_token_endpoint,
                form,
                auth_method=integration.oauth_token_endpoint_auth_method or "none",
                client_id=integration.oauth_client_id,
                client_secret=integration.oauth_client_secret,
                timeout=15.0,
            )
        except _TokenRequestError as exc:
            message = _oauth_error_text(exc, refresh=True)
            if not exc.transient:
                # فشل دائم (invalid_grant / invalid_client...): نمسح الرموز ليظهر زر إعادة الربط.
                clear_oauth_tokens(
                    integration_id,
                    last_status="error",
                    last_error=message,
                    enabled=False,
                )
            raise IntegrationError(message) from exc

        try:
            access_token, new_refresh_token, expires_at, scope = _parse_token_payload(
                payload, fallback_scope=integration.oauth_scope
            )
        except IntegrationError:
            raise
        final_refresh_token = new_refresh_token or integration.oauth_refresh_token
        updated = update_integration_oauth(
            integration_id,
            oauth_access_token=access_token,
            oauth_refresh_token=final_refresh_token,
            oauth_token_expires_at=expires_at,
            oauth_scope=scope,
        )
        if updated is None:
            raise IntegrationError("التكامل لم يعد موجوداً.")
        return access_token


__all__ = [
    "OAuthFlow",
    "OAuthMetadata",
    "OAuthStartResult",
    "cancel_flows_for_integration",
    "cancel_oauth",
    "disconnect_oauth",
    "discover_oauth_metadata",
    "get_oauth_status",
    "get_valid_access_token",
    "refresh_oauth_token",
    "sanitize_return_origin",
    "start_oauth",
]
