"""خدمة التكاملات: التحقق من الإعدادات، اكتشاف الأدوات، الكتالوج، والتنفيذ."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from ..schemas import (
    IntegrationCreate,
    IntegrationOut,
    IntegrationTestOut,
    IntegrationToolOut,
    IntegrationUpdate,
    ToolOut,
)
from ..tools import ToolInputError, get_registry
from .clients import (
    IntegrationError,
    call_mcp_tool,
    call_rest_tool,
    discover_mcp_tools,
    secret_mask,
    slugify_tool_name,
    timed,
    validate_arguments,
    validate_auth_header,
    validate_endpoint_url,
    validate_headers,
    validate_input_schema,
    validate_tool_name,
)
from .store import (
    StoredIntegration,
    clear_oauth_configuration as store_clear_oauth_configuration,
    create_integration as store_create_integration,
    delete_integration as store_delete_integration,
    get_integration,
    list_integrations,
    remove_tools_from_agents,
    set_integration_probe,
    update_integration as store_update_integration,
    update_integration_oauth as store_update_oauth_fields,
)


@dataclass(frozen=True)
class ExternalToolSpec:
    runtime_name: str
    original_name: str
    slug: str
    integration_id: str
    integration_name: str
    integration_kind: str
    integration_enabled: bool
    description: str
    parameters: dict[str, Any]
    requires_approval: bool

    @property
    def title_ar(self) -> str:
        if self.integration_kind == "rest":
            return self.integration_name
        return f"{self.integration_name} — {self.original_name}"

    @property
    def description_ar(self) -> str:
        if self.description:
            return self.description
        kind_label = "MCP" if self.integration_kind == "mcp" else "REST"
        return f"أداة خارجية «{self.original_name}» من تكامل {kind_label} باسم «{self.integration_name}»."

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.runtime_name,
                "description": self.description_ar,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }

    def catalog_item(self) -> dict[str, Any]:
        kind_label = "MCP" if self.integration_kind == "mcp" else "REST"
        return {
            "name": self.runtime_name,
            "title_ar": self.title_ar,
            "description_ar": self.description_ar,
            "category_ar": f"أداة خارجية عبر {kind_label}",
            "permission_ar": (
                "تتطلب موافقة بشرية قبل كل تنفيذ"
                if self.requires_approval
                else "تنفيذ خارجي مباشر دون موافقة (مفعّل من إعداد التكامل)"
            ),
            "risk_ar": (
                "عالٍ — عملية خارجية حساسة"
                if self.requires_approval
                else "متوسط — تكامل خارجي"
            ),
            "example_ar": f"استدعاء أداة «{self.title_ar}» ضمن تكامل «{self.integration_name}».",
            "parameters": self.parameters or {"type": "object", "properties": {}},
            "enabled": True,
            "source": "mcp" if self.integration_kind == "mcp" else "rest",
            "integration_id": self.integration_id,
            "integration_name": self.integration_name,
            "requires_approval": self.requires_approval,
        }


# ------------------------------ أسماء الأدوات والأوصاف ------------------------------


def runtime_tool_name(integration_id: str, slug: str) -> str:
    return f"ext_{integration_id}_{slug}"


def _mcp_tool_records(raw_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    used: set[str] = set()
    records: list[dict[str, Any]] = []
    for item in raw_tools:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        base = slugify_tool_name(name)
        slug = base[:34].rstrip("_-") or "tool"
        candidate = slug
        suffix = 2
        while candidate in used:
            tail = f"_{suffix}"
            candidate = f"{slug[: 34 - len(tail)]}{tail}"
            suffix += 1
        used.add(candidate)
        records.append(
            {
                "name": name,
                "slug": candidate,
                "description": str(item.get("description") or "").strip(),
                "parameters": item.get("parameters")
                if isinstance(item.get("parameters"), dict)
                else {"type": "object", "properties": {}},
            }
        )
    return records


def _rest_tool_records(integration: StoredIntegration) -> list[dict[str, Any]]:
    return [
        {
            "name": integration.tool_name,
            "slug": integration.tool_name,
            "description": integration.tool_description,
            "parameters": integration.input_schema or {"type": "object", "properties": {}},
        }
    ]


def _tool_records(integration: StoredIntegration) -> list[dict[str, Any]]:
    if integration.kind == "rest":
        return _rest_tool_records(integration)
    return integration.tools


def _runtime_names(integration: StoredIntegration, records: list[dict[str, Any]] | None = None) -> set[str]:
    source = records if records is not None else _tool_records(integration)
    return {
        runtime_tool_name(integration.id, str(item.get("slug") or ""))
        for item in source
        if item.get("slug")
    }


def _public_tool(integration: StoredIntegration, record: dict[str, Any]) -> IntegrationToolOut:
    slug = str(record.get("slug") or slugify_tool_name(str(record.get("name") or "tool")))
    return IntegrationToolOut(
        name=str(record.get("name") or slug),
        slug=slug,
        runtime_name=runtime_tool_name(integration.id, slug),
        description=str(record.get("description") or ""),
        parameters=record.get("parameters") if isinstance(record.get("parameters"), dict) else {},
        requires_approval=integration.approval_required,
    )


def integration_public(integration: StoredIntegration) -> IntegrationOut:
    tools = [_public_tool(integration, record) for record in _tool_records(integration)]
    return IntegrationOut(
        id=integration.id,
        name=integration.name,
        description=integration.description,
        kind=integration.kind,  # type: ignore[arg-type]
        endpoint=integration.endpoint,
        auth_type=integration.auth_type,  # type: ignore[arg-type]
        auth_header=integration.auth_header,
        has_auth_secret=bool(integration.auth_secret),
        auth_secret_masked=secret_mask(integration.auth_secret),
        headers=integration.headers,
        oauth_connected=bool(integration.oauth_access_token or integration.oauth_refresh_token),
        oauth_has_refresh_token=bool(integration.oauth_refresh_token),
        oauth_client_id=integration.oauth_client_id,
        oauth_has_client_secret=bool(integration.oauth_client_secret),
        oauth_client_source=integration.oauth_client_source,
        oauth_token_expires_at=integration.oauth_token_expires_at,
        oauth_scope=integration.oauth_scope,
        rest_method=integration.rest_method,
        tool_name=integration.tool_name,
        tool_description=integration.tool_description,
        input_schema=integration.input_schema,
        approval_required=integration.approval_required,
        enabled=integration.enabled,
        tools=tools,
        tools_count=len(tools),
        last_status=integration.last_status,  # type: ignore[arg-type]
        last_error=integration.last_error,
        last_tested_at=integration.last_tested_at,
        created_at=integration.created_at,
        updated_at=integration.updated_at,
    )


# ------------------------------ كتالوج الأدوات والتحقق ------------------------------


def external_tool_specs(*, enabled_only: bool = True) -> list[ExternalToolSpec]:
    specs: list[ExternalToolSpec] = []
    for integration in list_integrations():
        if enabled_only and not integration.enabled:
            continue
        for record in _tool_records(integration):
            slug = str(record.get("slug") or "").strip()
            if not slug:
                continue
            name = str(record.get("name") or slug)
            specs.append(
                ExternalToolSpec(
                    runtime_name=runtime_tool_name(integration.id, slug),
                    original_name=name,
                    slug=slug,
                    integration_id=integration.id,
                    integration_name=integration.name,
                    integration_kind=integration.kind,
                    integration_enabled=integration.enabled,
                    description=str(record.get("description") or "").strip(),
                    parameters=record.get("parameters")
                    if isinstance(record.get("parameters"), dict)
                    else {"type": "object", "properties": {}},
                    requires_approval=integration.approval_required,
                )
            )
    return specs


def get_external_tool_spec(runtime_name: str, *, enabled_only: bool = False) -> ExternalToolSpec | None:
    for spec in external_tool_specs(enabled_only=enabled_only):
        if spec.runtime_name == runtime_name:
            return spec
    return None


def tool_exists(name: str, *, enabled_only: bool = False) -> bool:
    return get_registry().has(name) or get_external_tool_spec(name, enabled_only=enabled_only) is not None


def build_tool_catalog() -> list[ToolOut]:
    items = [ToolOut(**item) for item in get_registry().catalog()]
    for spec in external_tool_specs(enabled_only=True):
        items.append(ToolOut(**spec.catalog_item()))
    return items


def _persist_probe_result(integration: StoredIntegration, **kwargs: Any) -> StoredIntegration | None:
    return set_integration_probe(integration.id, **kwargs)


# ------------------------------ التحقق من الإعدادات ------------------------------


def _clean_secret(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if any(char.isspace() or ord(char) < 32 for char in value):
        raise IntegrationError("قيمة المصادقة يجب ألا تحتوي على مسافات أو أسطر جديدة.")
    if len(value) < 4:
        raise IntegrationError("قيمة المصادقة قصيرة جداً. تأكد من نسخها كاملة.")
    return value


def _clean_oauth_client_id(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if len(value) > 512 or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        raise IntegrationError(
            "OAuth Client ID غير صالح. انسخه كاملاً من مزوّد الخدمة دون مسافات أو أسطر جديدة."
        )
    return value


def _clean_oauth_client_secret(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        raise IntegrationError("قيمة OAuth Client Secret يجب ألا تحتوي على مسافات أو أسطر جديدة.")
    if len(value) < 4:
        raise IntegrationError("قيمة OAuth Client Secret قصيرة جداً. تأكد من نسخها كاملة.")
    return value


def _validate_auth(
    *,
    kind: str,
    auth_type: str,
    auth_header: str,
    auth_secret: str | None,
    existing_secret: str | None = None,
) -> tuple[str, str | None]:
    if auth_type == "none":
        return "", None
    if auth_type == "oauth":
        if kind != "mcp":
            raise IntegrationError("مصادقة OAuth عبر المتصفح متاحة لتكاملات MCP فقط.")
        return "", None
    secret = auth_secret if auth_secret is not None else existing_secret
    if auth_type == "bearer":
        if not secret:
            raise IntegrationError("أدخل رمز المصادقة (Bearer Token) أو اختر «دون مصادقة».")
        return "", secret
    header = validate_auth_header(auth_header or "X-API-Key")
    if not secret:
        raise IntegrationError(f"أدخل قيمة ترويسة المصادقة «{header}» أو اختر «دون مصادقة».")
    return header, secret


def _validate_common(
    *,
    kind: str,
    name: str,
    description: str,
    rest_method: str,
    tool_name: str,
    tool_description: str,
    input_schema: dict[str, Any] | None,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if len(clean_name) < 2:
        raise IntegrationError("اسم التكامل يجب أن يتكون من حرفين على الأقل.")
    clean_description = (description or "").strip()
    if kind == "rest":
        clean_tool_name = validate_tool_name(tool_name)
        clean_tool_description = (tool_description or "").strip()
        if len(clean_tool_description) < 4:
            raise IntegrationError("أدخل وصفاً قصيراً لأداة REST ليتمكن النموذج من فهم وظيفتها.")
        clean_schema = validate_input_schema(input_schema)
        return {
            "name": clean_name,
            "description": clean_description,
            "rest_method": rest_method,
            "tool_name": clean_tool_name,
            "tool_description": clean_tool_description,
            "input_schema": clean_schema,
        }
    return {
        "name": clean_name,
        "description": clean_description,
        "rest_method": "GET",
        "tool_name": "",
        "tool_description": "",
        "input_schema": {},
    }


def create_integration(payload: IntegrationCreate) -> IntegrationOut:
    endpoint = validate_endpoint_url(payload.endpoint)
    headers = validate_headers(payload.headers)
    secret = _clean_secret(payload.auth_secret)
    auth_header, auth_secret = _validate_auth(
        kind=payload.kind,
        auth_type=payload.auth_type,
        auth_header=payload.auth_header,
        auth_secret=secret,
    )
    oauth_client_id = ""
    oauth_client_secret: str | None = None
    oauth_client_source = ""
    if payload.auth_type == "oauth":
        oauth_client_id = _clean_oauth_client_id(payload.oauth_client_id)
        oauth_client_secret = _clean_oauth_client_secret(payload.oauth_client_secret)
        if oauth_client_secret and not oauth_client_id:
            raise IntegrationError(
                "أدخل OAuth Client ID مع Client Secret، أو اترك الحقلين فارغين ليُسجَّل العميل تلقائياً."
            )
        oauth_client_source = "manual" if oauth_client_id else ""
    common = _validate_common(
        kind=payload.kind,
        name=payload.name,
        description=payload.description,
        rest_method=payload.rest_method,
        tool_name=payload.tool_name,
        tool_description=payload.tool_description,
        input_schema=payload.input_schema,
    )
    base = StoredIntegration(
        id="",
        name=common["name"],
        description=common["description"],
        kind=payload.kind,
        endpoint=endpoint,
        auth_type=payload.auth_type,
        auth_header=auth_header,
        auth_secret=auth_secret,
        headers=headers,
        rest_method=common["rest_method"],
        tool_name=common["tool_name"],
        tool_description=common["tool_description"],
        input_schema=common["input_schema"],
        approval_required=payload.approval_required,
        enabled=payload.enabled,
    )
    tools = _rest_tool_records(base) if payload.kind == "rest" else []
    integration = store_create_integration(
        name=common["name"],
        description=common["description"],
        kind=payload.kind,
        endpoint=endpoint,
        auth_type=payload.auth_type,
        auth_header=auth_header,
        auth_secret=auth_secret,
        headers=headers,
        rest_method=common["rest_method"],
        tool_name=common["tool_name"],
        tool_description=common["tool_description"],
        input_schema=common["input_schema"],
        approval_required=payload.approval_required,
        enabled=payload.enabled,
        tools=tools,
        last_status="connected" if payload.kind == "rest" else "untested",
    )
    if payload.auth_type == "oauth":
        integration = (
            store_update_oauth_fields(
                integration.id,
                oauth_client_id=oauth_client_id,
                oauth_client_secret=oauth_client_secret,
                oauth_client_source=oauth_client_source,
            )
            or integration
        )
    return integration_public(integration)


def _has_oauth_state(integration: StoredIntegration) -> bool:
    return bool(
        integration.auth_type == "oauth"
        or integration.oauth_client_id
        or integration.oauth_client_secret
        or integration.oauth_client_source
        or integration.oauth_access_token
        or integration.oauth_refresh_token
        or integration.oauth_token_endpoint
    )


def _resolve_oauth_update(
    existing: StoredIntegration,
    fields: dict[str, Any],
    *,
    new_auth_type: str,
    endpoint_changed: bool,
) -> tuple[dict[str, Any], bool, bool]:
    """يحسب تغييرات OAuth عند التعديل.

    يعيد: (حقول oauth_* الواجب تحديثها، هل مُسحت الرموز، هل يجب مسح إعداد OAuth بالكامل).
    """
    if new_auth_type != "oauth":
        # تغيير طريقة المصادقة بعيداً عن OAuth يمسح كل بيانات OAuth المحفوظة.
        return {}, False, _has_oauth_state(existing)

    if existing.auth_type != "oauth":
        client_id = _clean_oauth_client_id(fields.get("oauth_client_id") or "")
        client_secret = _clean_oauth_client_secret(fields.get("oauth_client_secret"))
        if client_secret and not client_id:
            raise IntegrationError(
                "أدخل OAuth Client ID مع Client Secret، أو اترك الحقلين فارغين ليُسجَّل العميل تلقائياً."
            )
        source = "manual" if client_id else ""
        return (
            {
                "oauth_client_id": client_id,
                "oauth_client_secret": client_secret,
                "oauth_client_source": source,
                "oauth_access_token": None,
                "oauth_refresh_token": None,
                "oauth_token_expires_at": None,
                "oauth_scope": "",
            },
            True,
            False,
        )

    client_id_provided = "oauth_client_id" in fields and fields["oauth_client_id"] is not None
    client_id = (
        _clean_oauth_client_id(fields["oauth_client_id"])
        if client_id_provided
        else existing.oauth_client_id
    )
    client_id_changed = client_id != existing.oauth_client_id
    incoming_secret = _clean_oauth_client_secret(fields.get("oauth_client_secret"))
    clear_secret = bool(fields.get("clear_oauth_client_secret"))
    if incoming_secret and not client_id:
        raise IntegrationError(
            "أدخل OAuth Client ID مع Client Secret، أو اترك الحقلين فارغين ليُسجَّل العميل تلقائياً."
        )

    if client_id_changed:
        client_secret = incoming_secret
        source = "manual" if client_id else ""
    else:
        if incoming_secret is not None:
            client_secret = incoming_secret
        elif clear_secret:
            client_secret = None
        else:
            client_secret = existing.oauth_client_secret
        if not client_id:
            client_secret = None
            source = ""
        else:
            source = existing.oauth_client_source or "manual"
            if source not in ("manual", "dynamic"):
                source = "manual"

    if endpoint_changed and existing.oauth_client_source == "dynamic":
        # العميل المسجَّل تلقائياً مرتبط بخادم التفويض القديم؛ يُعاد تسجيله عند الربط.
        client_id = ""
        client_secret = None
        source = ""

    credentials_changed = (
        client_id != existing.oauth_client_id
        or client_secret != existing.oauth_client_secret
        or source != existing.oauth_client_source
    )
    clear_tokens = credentials_changed or endpoint_changed
    updates: dict[str, Any] = {}
    if credentials_changed:
        updates.update(
            oauth_client_id=client_id,
            oauth_client_secret=client_secret,
            oauth_client_source=source,
        )
    if clear_tokens:
        updates.update(
            oauth_access_token=None,
            oauth_refresh_token=None,
            oauth_token_expires_at=None,
            oauth_scope="",
        )
    if endpoint_changed:
        # بيانات خادم التفويض مرتبطة بالعنوان القديم؛ تُكتشف من جديد عند الربط التالي.
        updates.update(
            oauth_token_endpoint="",
            oauth_revocation_endpoint="",
            oauth_resource="",
            oauth_token_endpoint_auth_method="none",
        )
    return updates, clear_tokens, False


def update_integration(integration_id: str, payload: IntegrationUpdate) -> IntegrationOut | None:
    existing = get_integration(integration_id)
    if existing is None:
        return None
    fields = payload.model_dump(exclude_unset=True)

    name = fields.get("name", existing.name)
    description = fields.get("description", existing.description)
    endpoint = validate_endpoint_url(fields.get("endpoint", existing.endpoint))
    headers = validate_headers(fields.get("headers", existing.headers))

    new_auth_type = fields.get("auth_type", existing.auth_type)
    new_auth_header = fields.get("auth_header", existing.auth_header)
    if "auth_secret" in fields and fields["auth_secret"] not in (None, ""):
        incoming_secret = _clean_secret(fields["auth_secret"])
    else:
        incoming_secret = None
    if new_auth_type in ("none", "oauth"):
        # عند الانتقال إلى «دون مصادقة» أو OAuth تُمسح الأسرار الثابتة القديمة.
        incoming_secret = None
        existing_secret_for_merge: str | None = None
    elif incoming_secret is not None:
        # السر الجديد يستبدل المحفوظ مباشرة.
        existing_secret_for_merge = None
    elif fields.get("clear_auth_secret"):
        existing_secret_for_merge = None
    else:
        # يُسمح بالإبقاء على السر المحفوظ فقط ما دامت طريقة المصادقة نفسها؛
        # تغيير نوع المصادقة يتطلب إدخال سر جديد.
        existing_secret_for_merge = (
            existing.auth_secret if new_auth_type == existing.auth_type else None
        )
    auth_header, auth_secret = _validate_auth(
        kind=existing.kind,
        auth_type=new_auth_type,
        auth_header=new_auth_header,
        auth_secret=incoming_secret,
        existing_secret=existing_secret_for_merge,
    )

    common = _validate_common(
        kind=existing.kind,
        name=name,
        description=description,
        rest_method=fields.get("rest_method", existing.rest_method),
        tool_name=fields.get("tool_name", existing.tool_name),
        tool_description=fields.get("tool_description", existing.tool_description),
        input_schema=fields["input_schema"] if "input_schema" in fields else existing.input_schema,
    )

    approval_required = fields.get("approval_required", existing.approval_required)
    enabled = fields.get("enabled", existing.enabled)

    oauth_updates, oauth_tokens_cleared, clear_oauth_all = _resolve_oauth_update(
        existing,
        fields,
        new_auth_type=new_auth_type,
        endpoint_changed=endpoint != existing.endpoint,
    )

    old_names = _runtime_names(existing)
    connection_changed = (
        existing.kind == "mcp"
        and (
            endpoint != existing.endpoint
            or new_auth_type != existing.auth_type
            or auth_header != existing.auth_header
            or auth_secret != existing.auth_secret
            or headers != existing.headers
            or oauth_tokens_cleared
        )
    )
    rest_config_changed = (
        existing.kind == "rest"
        and (
            endpoint != existing.endpoint
            or common["rest_method"] != existing.rest_method
            or common["tool_name"] != existing.tool_name
            or common["tool_description"] != existing.tool_description
            or common["input_schema"] != existing.input_schema
            or new_auth_type != existing.auth_type
            or auth_header != existing.auth_header
            or auth_secret != existing.auth_secret
            or headers != existing.headers
        )
    )

    if existing.kind == "rest":
        base = StoredIntegration(
            **{
                **existing.__dict__,
                "name": common["name"],
                "description": common["description"],
                "endpoint": endpoint,
                "auth_type": new_auth_type,
                "auth_header": auth_header,
                "auth_secret": auth_secret,
                "headers": headers,
                "rest_method": common["rest_method"],
                "tool_name": common["tool_name"],
                "tool_description": common["tool_description"],
                "input_schema": common["input_schema"],
                "approval_required": approval_required,
                "enabled": enabled,
            }
        )
        tools = _rest_tool_records(base)
        last_status = "connected" if rest_config_changed else existing.last_status
        last_error = "" if rest_config_changed else existing.last_error
        last_tested_at = None if rest_config_changed else existing.last_tested_at
    elif connection_changed:
        tools = []
        last_status = "untested"
        last_error = ""
        last_tested_at = None
    else:
        tools = existing.tools
        last_status = existing.last_status
        last_error = existing.last_error
        last_tested_at = existing.last_tested_at

    updated = store_update_integration(
        integration_id,
        name=common["name"],
        description=common["description"],
        endpoint=endpoint,
        auth_type=new_auth_type,
        auth_header=auth_header,
        auth_secret=auth_secret,
        headers=headers,
        rest_method=common["rest_method"],
        tool_name=common["tool_name"],
        tool_description=common["tool_description"],
        input_schema=common["input_schema"],
        approval_required=approval_required,
        enabled=enabled,
        tools=tools,
        last_status=last_status,
        last_error=last_error,
        last_tested_at=last_tested_at,
    )
    if updated is None:
        return None
    if clear_oauth_all:
        updated = store_clear_oauth_configuration(integration_id) or updated
    elif oauth_updates:
        updated = store_update_oauth_fields(integration_id, **oauth_updates) or updated
    if existing.kind == "mcp" and (connection_changed or clear_oauth_all):
        # أي تغيير في الاتصال أو المصادقة يُلغي محاولات الربط المعلّقة حتى لا تُحفظ رموز قديمة.
        from .oauth import cancel_flows_for_integration

        cancel_flows_for_integration(integration_id)
    new_names = _runtime_names(updated)
    if old_names - new_names:
        remove_tools_from_agents(old_names - new_names)
    return integration_public(updated)


def delete_integration(integration_id: str) -> bool:
    if get_integration(integration_id) is None:
        return False
    from .oauth import cancel_flows_for_integration

    cancel_flows_for_integration(integration_id)
    deleted = store_delete_integration(integration_id)
    if deleted is None:
        return False
    remove_tools_from_agents(_runtime_names(deleted))
    return True


def probe_integration(integration_id: str) -> IntegrationTestOut | None:
    integration = get_integration(integration_id)
    if integration is None:
        return None
    if integration.kind == "rest":
        records = _rest_tool_records(integration)
        updated = _persist_probe_result(
            integration,
            tools=records,
            last_status="connected",
            last_error="",
        )
        assert updated is not None
        public = integration_public(updated)
        return IntegrationTestOut(
            ok=True,
            message=(
                "إعداد REST صالح ومخطط المدخلات متوافق. سيُستدعى العنوان الفعلي عند أول "
                "تنفيذ للمهمة، وتُطلب موافقتك قبلها إن كان التكامل يتطلب موافقة."
            ),
            latency_ms=0,
            tools=public.tools,
            tools_count=public.tools_count,
        )
    try:
        raw_tools, latency_ms = timed(discover_mcp_tools, integration)
    except IntegrationError as exc:
        failed = _persist_probe_result(
            integration,
            tools=None,
            last_status="error",
            last_error=exc.message[:500],
        )
        assert failed is not None
        return IntegrationTestOut(
            ok=False,
            message=exc.message,
            latency_ms=0,
            tools=[],
            tools_count=0,
        )
    except Exception as exc:  # noqa: BLE001 - نُحوّل أي خطأ غير متوقع لرسالة عربية
        message = f"فشل الاتصال بخادم MCP: {type(exc).__name__}"
        failed = _persist_probe_result(
            integration,
            tools=None,
            last_status="error",
            last_error=message[:500],
        )
        assert failed is not None
        return IntegrationTestOut(ok=False, message=message, tools=[], tools_count=0)
    records = _mcp_tool_records(raw_tools)
    old_names = _runtime_names(integration)
    updated = _persist_probe_result(
        integration,
        tools=records,
        last_status="connected",
        last_error="",
    )
    assert updated is not None
    new_names = _runtime_names(updated)
    if old_names - new_names:
        remove_tools_from_agents(old_names - new_names)
    public = integration_public(updated)
    if public.tools_count:
        message = f"تم الاتصال بخادم MCP واكتشاف {public.tools_count} أداة."
    else:
        message = "تم الاتصال بخادم MCP، لكنه لم يعلن عن أي أدوات قابلة للاستدعاء."
    return IntegrationTestOut(
        ok=True,
        message=message,
        latency_ms=latency_ms,
        tools=public.tools,
        tools_count=public.tools_count,
    )


# ------------------------------ التنفيذ ------------------------------


def _execute_external_sync(spec: ExternalToolSpec, arguments: dict[str, Any]) -> dict[str, Any]:
    integration = get_integration(spec.integration_id)
    if integration is None:
        raise ToolInputError("التكامل الخارجي المرتبط بهذه الأداة لم يعد موجوداً.")
    if not integration.enabled:
        raise ToolInputError(f"التكامل الخارجي «{integration.name}» معطّل حالياً. فعّله من صفحة «التكاملات».")
    record = None
    for candidate in _tool_records(integration):
        slug = str(candidate.get("slug") or "")
        if runtime_tool_name(integration.id, slug) == spec.runtime_name:
            record = candidate
            break
    if record is None:
        raise ToolInputError(
            f"الأداة «{spec.original_name}» لم تعد متاحة في التكامل «{integration.name}». "
            "أعد اختبار الاتصال أو حدّث إعدادات الوكيل."
        )
    schema = record.get("parameters") if isinstance(record.get("parameters"), dict) else {}
    validated = validate_arguments(schema, arguments)
    try:
        if integration.kind == "mcp":
            return call_mcp_tool(integration, str(record.get("name") or spec.original_name), validated)
        return call_rest_tool(integration, validated)
    except IntegrationError as exc:
        raise ToolInputError(exc.message) from exc


async def execute_external_tool(spec: ExternalToolSpec, arguments: dict[str, Any]) -> dict[str, Any]:
    # عملاء HTTP متزامنون؛ ننقلهم إلى خيط كي لا يتجمد حلقة الأحداث أثناء انتظار الشبكة.
    return await asyncio.to_thread(_execute_external_sync, spec, arguments)
