"""تكاملات الأدوات الخارجية: عملاء MCP وREST، التخزين، والكتالوج."""
from .clients import IntegrationError
from .service import (
    ExternalToolSpec,
    build_tool_catalog,
    create_integration,
    delete_integration,
    execute_external_tool,
    external_tool_specs,
    get_external_tool_spec,
    integration_public,
    probe_integration,
    runtime_tool_name,
    tool_exists,
    update_integration,
)

__all__ = [
    "ExternalToolSpec",
    "IntegrationError",
    "build_tool_catalog",
    "create_integration",
    "delete_integration",
    "execute_external_tool",
    "external_tool_specs",
    "get_external_tool_spec",
    "integration_public",
    "probe_integration",
    "runtime_tool_name",
    "tool_exists",
    "update_integration",
]
