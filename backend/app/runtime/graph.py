"""محرّك التنفيذ المبني على LangGraph.

المخطط:
    START ← عقدة التفكير (النموذج اللغوي)
              ├── إذا طلب أدوات → عقدة تنفيذ الأدوات → عودة إلى التفكير
              └── إذا أنتج إجابة نهائية أو حدث خطأ → END

كل تنفيذ يحتفظ بأثر كامل: خطوات النموذج، استدعاءات الأدوات، المدخلات والمخرجات المختصرة،
الزمن، الرموز، والتكلفة التقديرية.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..integrations import execute_external_tool, external_tool_specs
from ..storage_settings import get_workspace_paths
from ..schemas import AgentOut, PendingApprovalOut, RunOut
from ..skills import resolve_agent_skills
from ..tools import BaseTool, ToolInputError, get_registry
from .prompts import build_system_prompt
from .providers import LLMError, get_adapter
from .token_policy import output_token_limit

logger = logging.getLogger("wakil.runtime")

TOOL_TITLES_FALLBACK = {
    "calculator": "الآلة الحاسبة",
    "database_lookup": "البحث في قاعدة البيانات",
    "file_reader": "قارئ الملفات",
    "file_create": "إنشاء ملف",
    "file_edit": "تعديل ملف",
    "document_search": "البحث في المستندات",
    "screen_capture": "التقاط الشاشة",
    "web_browse": "تصفّح الويب",
}


# حد تقني مرتفع جداً عند تفعيل "خطوات بلا حد": عملياً يتوقف النموذج بحدود سياقه أو بإجابته.
UNLIMITED_STEP_RECURSION_LIMIT = 100_000


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class _PromptTool:
    """وصف مختصر لأداة خارجية يُعرض للنموذج ضمن قائمة الأدوات المفعّلة."""

    name: str
    title_ar: str


class AgentState(TypedDict, total=False):
    messages: list[dict[str, Any]]
    steps: list[dict[str, Any]]
    tool_rounds: int
    llm_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    final_answer: str
    error: str | None
    planned_calls: list[dict[str, Any]]
    pending_approval: dict[str, Any] | None
    approval_decisions: dict[str, dict[str, str]]
    # صور نتجت عن أدوات أثناء جولة تنفيذ الأدوات وتُرسل للنموذج في رسالة مستخدم تالية.
    pending_images: list[dict[str, str]]


@dataclass
class AgentExecutionResult:
    status: str
    final_output: str = ""
    error: str | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    pending_approval: dict[str, Any] | None = None
    internal_state: dict[str, Any] | None = None


def _trace(
    *,
    kind: str,
    title: str,
    detail: str,
    status: str,
    duration_ms: int,
    step_index: int,
    tool: str | None = None,
    input_data: dict[str, Any] | None = None,
    output_preview: str | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    step: dict[str, Any] = {
        "index": step_index,
        "type": kind,
        "title": title,
        "detail": detail,
        "status": status,
        "duration_ms": max(0, int(duration_ms)),
    }
    if tool:
        step["tool"] = tool
    if input_data is not None:
        step["input"] = input_data
    if output_preview is not None:
        step["output_preview"] = output_preview
    if meta:
        step["meta"] = meta
    return step


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _is_truncated_finish(finish_reason: str) -> bool:
    """هل توقف التوليد لأن الرد بلغ سقف رموز الإخراج؟"""
    return (finish_reason or "").strip().lower() in {"length", "max_tokens", "max_output_tokens"}


# الحقول التي يحتاجها النموذج فعلاً من كل أداة؛ تُحذف الحقول الوصفية المكررة
# (مثل نص الاستعلام أو الملاحظات الثابتة) من الرسائل المرسلة لتوفير الرموز.
_TOOL_MODEL_FIELDS: dict[str, tuple[str, ...]] = {
    "calculator": ("expression", "result"),
    "database_lookup": ("columns", "rows", "row_count", "truncated"),
    "file_reader": ("file", "title", "content", "truncated"),
    "file_create": ("file", "action", "char_count", "bytes_written", "sensitive"),
    "file_edit": (
        "file",
        "action",
        "replacements",
        "char_count",
        "changed",
        "backup_created",
        "sensitive",
    ),
    "document_search": ("query", "result_count", "results", "notice"),
    "screen_capture": (
        "image_id",
        "filename",
        "file",
        "width",
        "height",
        "monitor",
        "size_bytes",
        "mime_type",
        "captured_at",
        "note_ar",
    ),
    "web_browse": (
        "action",
        "query",
        "provider",
        "result_count",
        "results",
        "url",
        "final_url",
        "title",
        "description",
        "domain",
        "status",
        "content_type",
        "content",
        "returned_chars",
        "truncated",
        "fetched_at",
        "note_ar",
    ),
}


def _compact_tool_data(tool_name: str, data: dict[str, Any]) -> dict[str, Any]:
    fields = _TOOL_MODEL_FIELDS.get(tool_name)
    if not fields:
        return data
    return {key: data[key] for key in fields if key in data}


def _memory_block(memory_runs: list[RunOut], agent: AgentOut) -> str:
    if not agent.memory_enabled or not memory_runs:
        return ""
    lines = [
        "ذاكرة الجلسة (ملخصات مهام سابقة لهذا الوكيل؛ استخدمها للاستمرارية فقط عند ارتباطها بالمهمة الحالية، ولا تعتبرها معلومات جديدة من المستخدم):"
    ]
    for index, run in enumerate(memory_runs, start=1):
        lines.append(f"[سابقة {index}] {_clip(run.task, 160)}")
        lines.append(f"[خلاصة {index}] {_clip(run.final_output, 320)}")
    return "\n".join(lines)


def _tool_outcome_detail(tool: BaseTool, data: dict[str, Any]) -> str:
    if tool.name == "database_lookup":
        count = data.get("row_count", len(data.get("rows") or []))
        text = f"أُعيدت {count} صفاً من قاعدة البيانات"
        if data.get("truncated"):
            text += " (النتيجة مختصرة عند الحد الأقصى)"
        return text + "."
    if tool.name == "calculator":
        return f"ناتج العملية الحسابية: {data.get('result')}."
    if tool.name == "file_reader":
        path = data.get("file", "")
        chars = data.get("returned_chars", 0)
        return f"قُرئ الملف «{path}» ({chars} حرفاً) وأُعيد محتواه إلى النموذج."
    if tool.name == "file_create":
        path = data.get("file", "")
        chars = data.get("char_count", 0)
        return f"أُنشئ الملف «{path}» داخل مجلد المعرفة ({chars} حرفاً) بعد موافقة المستخدم."
    if tool.name == "file_edit":
        path = data.get("file", "")
        replacements = data.get("replacements", 1)
        return (
            f"عُدِّل الملف «{path}» داخل مجلد المعرفة ({replacements} استبدال) "
            "وحُفظت نسخة احتياطية من نسخته السابقة."
        )
    if tool.name == "document_search":
        count = data.get("result_count", len(data.get("results") or []))
        if not count:
            return "لم يُعثر على مقاطع مطابقة في المستندات المرفوعة."
        return f"أُعيدت {count} مقاطع من المستندات المرفوعة مع مراجعها ومصادرها."
    if tool.name == "web_browse":
        action = str(data.get("action") or "search")
        if action == "search":
            count = data.get("result_count", len(data.get("results") or []))
            provider = data.get("provider") or "duckduckgo"
            return f"أُجري بحث ويب عبر {provider} وأُعيدت {count} نتيجة إلى النموذج."
        url = data.get("final_url") or data.get("url") or ""
        chars = data.get("returned_chars") or len(str(data.get("content") or ""))
        return f"جُلب محتوى الصفحة «{url}» ({chars} حرفاً) وأُعيد إلى النموذج كمصدر خارجي غير موثوق."
    if tool.name == "screen_capture":
        width = data.get("width", 0)
        height = data.get("height", 0)
        monitor = data.get("monitor") or "الشاشة"
        file_name = data.get("file") or data.get("filename") or "لقطة الشاشة"
        return (
            f"التُقطت لقطة شاشة من {monitor} ({width}×{height} بكسل) وحُفظت في «{file_name}» "
            "وأُرسلت الصورة إلى النموذج للتحليل البصري."
        )
    return "نُفِّذت الأداة وأُعيدت نتيجتها إلى النموذج."


def _mark_approval_step(
    steps: list[dict[str, Any]],
    call_id: str,
    decision: str,
    note: str,
    title: str,
    *,
    external: bool = True,
) -> None:
    """تحديث خطوة الانتظار المعلّقة إلى حالة الموافقة أو الرفض بعد قرار المستخدم."""
    for step in steps:
        if step.get("type") != "approval" or step.get("status") != "pending":
            continue
        meta = step.get("meta") if isinstance(step.get("meta"), dict) else {}
        if meta.get("tool_call_id") != call_id:
            continue
        approved = decision == "approve"
        step["status"] = "success" if approved else "error"
        action = "وافق المستخدم على تنفيذ" if approved else "رفض المستخدم تنفيذ"
        target = "الأداة الخارجية" if external else "الأداة"
        step["detail"] = f"{action} {target} «{title}»." + (
            f" ملاحظة المستخدم: {note}" if note else ""
        )
        meta["approval"] = "approved" if approved else "rejected"
        if note:
            meta["note"] = note
        step["meta"] = meta
        return


def _pending_approval_model(pending: dict[str, Any]) -> PendingApprovalOut:
    return PendingApprovalOut(
        tool_call_id=str(pending.get("tool_call_id") or ""),
        tool_name=str(pending.get("tool_name") or ""),
        tool_title=str(pending.get("tool_title") or ""),
        integration_id=str(pending.get("integration_id") or ""),
        integration_name=str(pending.get("integration_name") or ""),
        integration_kind=str(pending.get("integration_kind") or ""),
        files_dir=(
            str(pending.get("files_dir"))
            if isinstance(pending.get("files_dir"), str) and pending.get("files_dir")
            else None
        ),
        arguments=pending.get("arguments") if isinstance(pending.get("arguments"), dict) else {},
        reason=str(pending.get("reason") or ""),
        requested_at=str(pending.get("requested_at") or ""),
    )


async def execute_agent(
    agent: AgentOut,
    task: str,
    *,
    memory_runs: list[RunOut] | None = None,
    resume_state: dict[str, Any] | None = None,
    approval_decisions: dict[str, dict[str, Any]] | None = None,
    elapsed_offset_ms: int = 0,
    user_content: str | None = None,
    images: list[dict[str, str]] | None = None,
) -> AgentExecutionResult:
    """ينفّذ مهمة واحدة عبر مخطط LangGraph ويعيد نتيجة كاملة قابلة للتخزين والعرض.

    عندما يطلب النموذج أداة حساسة (خارجية أو محلية مثل إنشاء الملفات وتعديلها)
    تتطلب موافقة بشرية يتوقف التنفيذ ويعيد حالة داخلية قابلة للحفظ، ثم يُستأنف
    لاحقاً عبر `resume_state` وقرار المستخدم.
    """
    started_total = time.perf_counter() - max(0, int(elapsed_offset_ms)) / 1000.0
    registry = get_registry()
    tools: list[BaseTool] = registry.resolve(agent.tools)
    tool_map: dict[str, BaseTool] = {tool.name: tool for tool in tools}
    all_external = {spec.runtime_name: spec for spec in external_tool_specs(enabled_only=True)}
    external_map = {
        name: all_external[name] for name in agent.tools if name in all_external
    }
    tool_schemas: list[dict[str, Any]] = []
    for name in agent.tools:
        if name in tool_map:
            tool_schemas.append(tool_map[name].openai_schema())
        elif name in external_map:
            tool_schemas.append(external_map[name].openai_schema())
    prompt_tools: list[Any] = [*tools, *(_PromptTool(spec.runtime_name, spec.title_ar) for spec in external_map.values())]
    output_limit = output_token_limit(agent.provider, agent.model, agent.max_output_tokens)
    unlimited_steps = bool(getattr(agent, "unlimited_steps", False))

    try:
        adapter = get_adapter(agent.provider, agent.model, agent.max_output_tokens)
    except LLMError as exc:
        elapsed = int((time.perf_counter() - started_total) * 1000)
        return AgentExecutionResult(
            status="failed",
            error=exc.message,
            steps=[
                _trace(
                    kind="error",
                    title="تعذّر تهيئة مزوّد النموذج",
                    detail=exc.message,
                    status="error",
                    duration_ms=elapsed,
                    step_index=0,
                )
            ],
            duration_ms=elapsed,
        )

    mounted_skills, skipped_skills = resolve_agent_skills(agent)
    if skipped_skills:
        logger.warning("Skipped skills for agent %s: %s", agent.id, skipped_skills)
    system_prompt = build_system_prompt(
        agent,
        prompt_tools,
        _memory_block(memory_runs or [], agent),
        skills=mounted_skills,
    )
    user_message: dict[str, Any] = {"role": "user", "content": user_content or task}
    if images:
        user_message["images"] = [dict(image) for image in images]
    initial_messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        user_message,
    ]

    async def reason_node(state: AgentState) -> AgentState:
        started = time.perf_counter()
        steps = list(state.get("steps", []))
        tool_rounds = state.get("tool_rounds", 0)
        offer_tools = unlimited_steps or tool_rounds < agent.max_steps
        try:
            response = await adapter.complete(
                state["messages"],
                tool_schemas if offer_tools else [],
            )
        except LLMError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            steps.append(
                _trace(
                    kind="error",
                    title="فشل استدعاء النموذج اللغوي",
                    detail=exc.message,
                    status="error",
                    duration_ms=elapsed,
                    step_index=len(steps),
                    meta={"model": agent.model, "provider": agent.provider},
                )
            )
            return {"error": exc.message, "steps": steps}
        except Exception as exc:  # خطأ غير متوقع
            logger.exception("Unexpected LLM failure")
            elapsed = int((time.perf_counter() - started) * 1000)
            message = "حدث خطأ غير متوقع أثناء استدعاء النموذج اللغوي. راجع سجل الخادم لمزيد من التفاصيل."
            steps.append(
                _trace(
                    kind="error",
                    title="خطأ غير متوقع في النموذج",
                    detail=message,
                    status="error",
                    duration_ms=elapsed,
                    step_index=len(steps),
                    meta={"model": agent.model, "provider": agent.provider, "error_type": type(exc).__name__},
                )
            )
            return {"error": message, "steps": steps}

        elapsed = int((time.perf_counter() - started) * 1000)
        effective_limit = response.max_output_tokens or output_limit
        truncated = _is_truncated_finish(response.finish_reason)
        updates: dict[str, Any] = {
            "llm_calls": state.get("llm_calls", 0) + 1,
            "input_tokens": state.get("input_tokens", 0) + response.input_tokens,
            "output_tokens": state.get("output_tokens", 0) + response.output_tokens,
            "cost_usd": state.get("cost_usd", 0.0) + response.cost_usd,
        }
        step_meta = {
            "model": response.model_used or agent.model,
            "provider": agent.provider,
            "model_call": state.get("llm_calls", 0) + 1,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "cost_usd": round(response.cost_usd, 8),
            "tool_rounds_limit": None if unlimited_steps else agent.max_steps,
            "unlimited_steps": unlimited_steps,
            "tools_offered": offer_tools,
            "skills": [skill.id for skill in mounted_skills],
        }
        if skipped_skills:
            step_meta["skills_skipped"] = skipped_skills
        if effective_limit > 0:
            step_meta["max_output_tokens"] = effective_limit
        if response.cap_adjusted:
            step_meta["output_cap_adjusted"] = True
        if response.finish_reason:
            step_meta["finish_reason"] = response.finish_reason
        if truncated:
            step_meta["truncated"] = True

        if response.tool_calls:
            if not offer_tools:
                message = (
                    f"طلب النموذج أدوات إضافية بعد استنفاد الحد الأقصى لجولات الأدوات ({agent.max_steps}). "
                    "زد الحد الأقصى لخطوات الوكيل أو بسّط المهمة."
                )
                steps.append(
                    _trace(
                        kind="error",
                        title="تجاوز الحد الأقصى للخطوات",
                        detail=message,
                        status="error",
                        duration_ms=elapsed,
                        step_index=len(steps),
                        meta=step_meta,
                    )
                )
                return {**updates, "error": message, "steps": steps}
            serialized_calls = []
            for index, call in enumerate(response.tool_calls):
                call_id = str(call.id or "").strip() or (
                    f"call_{state.get('llm_calls', 0) + 1}_{index}"
                )
                serialized_calls.append(
                    {"id": call_id, "name": call.name, "arguments": call.arguments}
                )
            assistant_message = {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": serialized_calls,
            }
            names = []
            for call in response.tool_calls:
                if call.name in tool_map:
                    names.append(tool_map[call.name].title_ar)
                elif call.name in external_map:
                    names.append(external_map[call.name].title_ar)
                else:
                    names.append(call.name)
            titles_text = "، ".join(dict.fromkeys(names))
            steps.append(
                _trace(
                    kind="llm",
                    title="تحليل المهمة واختيار الأدوات",
                    detail=f"قرر النموذج استخدام {len(response.tool_calls)} أداة: {titles_text}.",
                    status="success",
                    duration_ms=elapsed,
                    step_index=len(steps),
                    meta={**step_meta, "chosen_tools": [c.name for c in response.tool_calls]},
                )
            )
            return {
                **updates,
                "messages": [*state["messages"], assistant_message],
                "steps": steps,
                "planned_calls": serialized_calls,
            }

        content = (response.content or "").strip()
        if not content:
            if truncated:
                message = (
                    f"توقف النموذج عند سقف رموز الإخراج ({effective_limit:,}) قبل إنتاج إجابة ظاهرة. "
                    "ارفع سقف رموز الإخراج من إعدادات الوكيل أو استخدم نموذجاً لا يستهلك رموز تفكير طويلة."
                )
                error_title = "توقف النموذج عند سقف رموز الإخراج"
            else:
                message = "انتهى استدعاء النموذج دون إنتاج نص للإجابة. حاول إعادة صياغة المهمة."
                error_title = "إجابة فارغة من النموذج"
            steps.append(
                _trace(
                    kind="error",
                    title=error_title,
                    detail=message,
                    status="error",
                    duration_ms=elapsed,
                    step_index=len(steps),
                    meta=step_meta,
                )
            )
            return {**updates, "error": message, "steps": steps}

        answer_detail = (
            f"أنتج النموذج إجابة نهائية من {len(content)} حرفاً"
            + (" بناءً على مخرجات الأدوات." if state.get("tool_calls", 0) else " دون الحاجة إلى أدوات.")
        )
        if truncated:
            answer_detail += (
                f" وصلت الإجابة إلى سقف رموز الإخراج ({effective_limit:,})؛ "
                "يمكنك رفع السقف من إعدادات الوكيل إذا أردت إجابة أطول."
            )
        steps.append(
            _trace(
                kind="llm",
                title="صياغة الإجابة النهائية",
                detail=answer_detail,
                status="success",
                duration_ms=elapsed,
                step_index=len(steps),
                meta=step_meta,
            )
        )
        return {
            **updates,
            "messages": [*state["messages"], {"role": "assistant", "content": content}],
            "steps": steps,
            "final_answer": content,
            "planned_calls": [],
        }

    async def act_node(state: AgentState) -> AgentState:
        planned = [dict(call) for call in (state.get("planned_calls") or [])]
        messages = list(state.get("messages", []))
        steps = list(state.get("steps", []))
        tool_calls_total = state.get("tool_calls", 0)
        tool_rounds = state.get("tool_rounds", 0)
        decisions = dict(state.get("approval_decisions") or {})
        pending_images = [
            dict(item)
            for item in (state.get("pending_images") or [])
            if isinstance(item, dict) and item.get("id")
        ]

        while planned:
            call = planned[0]
            started = time.perf_counter()
            call_id = str(call.get("id") or "")
            name = str(call.get("name") or "")
            arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
            tool = tool_map.get(name)
            spec = None if tool is not None else external_map.get(name)
            if tool is not None:
                title = tool.title_ar
            elif spec is not None:
                title = spec.title_ar
            else:
                title = TOOL_TITLES_FALLBACK.get(name, "أداة غير معروفة")

            approval_meta: dict[str, Any] = {}
            builtin_approval = tool is not None and tool.requires_approval
            external_approval = spec is not None and spec.requires_approval
            if builtin_approval or external_approval:
                decision_entry = decisions.pop(call_id, None)
                if decision_entry is None:
                    if spec is not None:
                        kind_label = "MCP" if spec.integration_kind == "mcp" else "REST"
                        approval_detail = (
                            f"توقّف التنفيذ قبل استدعاء الأداة الخارجية «{spec.title_ar}» "
                            f"({spec.integration_name}) بانتظار موافقة بشرية."
                        )
                        pending = {
                            "tool_call_id": call_id,
                            "tool_name": name,
                            "tool_title": spec.title_ar,
                            "integration_id": spec.integration_id,
                            "integration_name": spec.integration_name,
                            "integration_kind": spec.integration_kind,
                            "arguments": arguments,
                            "reason": (
                                f"الأداة «{spec.title_ar}» عملية خارجية عبر {kind_label} "
                                "وتتطلب موافقتك قبل التنفيذ لأنها قد تُنشئ بيانات أو تعدّلها أو تحذفها."
                            ),
                            "requested_at": _now_iso(),
                        }
                    else:
                        assert tool is not None
                        group = tool.approval_group_ar
                        approval_detail = (
                            f"توقّف التنفيذ قبل تنفيذ الأداة المحلية «{tool.title_ar}» "
                            f"({group}) بانتظار موافقة بشرية."
                        )
                        pending = {
                            "tool_call_id": call_id,
                            "tool_name": name,
                            "tool_title": tool.title_ar,
                            "integration_id": "builtin",
                            "integration_name": group,
                            "integration_kind": "builtin",
                            "files_dir": str(get_workspace_paths().files_dir),
                            "arguments": arguments,
                            "reason": tool.approval_reason(arguments),
                            "requested_at": _now_iso(),
                        }
                    steps.append(
                        _trace(
                            kind="approval",
                            title="بانتظار موافقة المستخدم",
                            detail=approval_detail,
                            status="pending",
                            duration_ms=0,
                            step_index=len(steps),
                            tool=name,
                            input_data=arguments,
                            meta={
                                "tool_call_id": call_id,
                                "integration_id": pending["integration_id"],
                                "integration_name": pending["integration_name"],
                                "integration_kind": pending["integration_kind"],
                                "approval": "pending",
                            },
                        )
                    )
                    return {
                        "messages": messages,
                        "steps": steps,
                        "tool_calls": tool_calls_total,
                        "tool_rounds": tool_rounds,
                        "planned_calls": planned,
                        "pending_approval": pending,
                        "approval_decisions": decisions,
                        "pending_images": pending_images,
                    }

                decision = str(decision_entry.get("decision") or "")
                note = str(decision_entry.get("note") or "").strip()
                _mark_approval_step(
                    steps,
                    call_id,
                    decision,
                    note,
                    title,
                    external=spec is not None,
                )
                if decision != "approve":
                    if spec is not None:
                        error = f"رفض المستخدم تنفيذ الأداة الخارجية «{title}»."
                        reject_meta: dict[str, Any] = {
                            "integration_id": spec.integration_id,
                            "integration_name": spec.integration_name,
                            "integration_kind": spec.integration_kind,
                        }
                    else:
                        error = f"رفض المستخدم تنفيذ الأداة «{title}»."
                        reject_meta = {}
                    error += f" ملاحظة المستخدم: {note}" if note else ""
                    elapsed = int((time.perf_counter() - started) * 1000)
                    content = json.dumps(
                        {"ok": False, "error": error}, ensure_ascii=False, default=str
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": name,
                            "content": content,
                        }
                    )
                    tool_calls_total += 1
                    steps.append(
                        _trace(
                            kind="tool",
                            title=title,
                            detail=error,
                            status="error",
                            duration_ms=elapsed,
                            step_index=len(steps),
                            tool=name or "unknown",
                            input_data=arguments,
                            output_preview=_clip(content, 800),
                            meta={
                                "outcome": "error",
                                "approval": "rejected",
                                **reject_meta,
                                **({"note": note} if note else {}),
                            },
                        )
                    )
                    planned.pop(0)
                    continue
                approval_meta = {"approval": "approved", **({"note": note} if note else {})}
            elif spec is not None:
                approval_meta = {"approval": "not_required"}

            envelope: dict[str, Any]
            status = "success"
            detail: str
            citation_meta: list[dict[str, Any]] = []
            image_refs: list[dict[str, str]] = []
            if tool is None and spec is None:
                error = f"الأداة «{name}» غير متاحة لهذا الوكيل أو غير مسجّلة في سجل الأدوات."
                envelope = {"ok": False, "error": error}
                status = "error"
                detail = error
            else:
                try:
                    if tool is not None:
                        data = await tool.execute(arguments)
                        envelope = {"ok": True, "data": _compact_tool_data(name, data)}
                        detail = _tool_outcome_detail(tool, data)
                        if name == "screen_capture":
                            attachment_id = str(data.get("image_id") or "")
                            if attachment_id:
                                image_ref = {
                                    "id": attachment_id,
                                    "filename": str(data.get("filename") or "screenshot.png"),
                                    "mime_type": str(data.get("mime_type") or "image/png"),
                                }
                                image_refs.append(image_ref)
                                pending_images.append(image_ref)
                        if name == "document_search":
                            for item in data.get("results") or []:
                                if not isinstance(item, dict):
                                    continue
                                raw_score = item.get("score")
                                citation_meta.append(
                                    {
                                        "citation": str(item.get("citation") or ""),
                                        "document_id": str(item.get("document_id") or ""),
                                        "document": str(item.get("document") or ""),
                                        "title": str(item.get("title") or ""),
                                        "location": str(item.get("location") or ""),
                                        "score": float(raw_score)
                                        if isinstance(raw_score, (int, float))
                                        else 0.0,
                                        "snippet": _clip(str(item.get("content") or ""), 280),
                                    }
                                )
                    else:
                        assert spec is not None
                        data = await execute_external_tool(spec, arguments)
                        envelope = {"ok": True, "data": data}
                        kind_label = "MCP" if spec.integration_kind == "mcp" else "REST"
                        detail = (
                            f"نُفِّذت الأداة الخارجية «{spec.title_ar}» عبر {kind_label} "
                            "وأُعيدت نتيجتها إلى النموذج."
                        )
                except ToolInputError as exc:
                    envelope = {"ok": False, "error": exc.message}
                    status = "error"
                    detail = exc.message
                except Exception:  # لا نُسقط التنفيذ بالكامل بسبب أداة واحدة
                    logger.exception("Tool %s crashed", name)
                    error = "حدث خطأ غير متوقع داخل الأداة. لم تُعدّل أي بيانات، ويمكن إعادة المحاولة."
                    envelope = {"ok": False, "error": error}
                    status = "error"
                    detail = error

            elapsed = int((time.perf_counter() - started) * 1000)
            content = json.dumps(envelope, ensure_ascii=False, default=str)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": content,
                }
            )
            tool_calls_total += 1
            step_meta: dict[str, Any] = {"outcome": status, **approval_meta}
            if citation_meta:
                step_meta["citations"] = citation_meta
            if image_refs:
                step_meta["images"] = image_refs
            if spec is not None:
                step_meta.update(
                    {
                        "integration_id": spec.integration_id,
                        "integration_name": spec.integration_name,
                        "integration_kind": spec.integration_kind,
                    }
                )
            steps.append(
                _trace(
                    kind="tool",
                    title=title,
                    detail=detail,
                    status=status,
                    duration_ms=elapsed,
                    step_index=len(steps),
                    tool=name or "unknown",
                    input_data=arguments,
                    output_preview=_clip(content, 800),
                    meta=step_meta,
                )
            )
            planned.pop(0)

        if pending_images:
            lines = [
                "تم التقاط صورة/صور شاشة بواسطة أداة screen_capture. "
                "الصور مرفقة أدناه للتحليل البصري، فاستخدم ما تراه فيها مع نتائج الأدوات السابقة:"
            ]
            for item in pending_images:
                lines.append(f"- {item.get('filename') or item.get('id')}")
            messages.append(
                {
                    "role": "user",
                    "content": "\n".join(lines),
                    "images": [dict(item) for item in pending_images],
                }
            )
            pending_images = []

        return {
            "messages": messages,
            "steps": steps,
            "tool_calls": tool_calls_total,
            "tool_rounds": tool_rounds + 1,
            "planned_calls": [],
            "pending_approval": None,
            "pending_images": pending_images,
        }

    def route_after_reason(state: AgentState) -> str:
        if state.get("error"):
            return "end"
        if state.get("planned_calls"):
            return "act"
        return "end"

    def route_after_act(state: AgentState) -> str:
        if state.get("pending_approval"):
            return "end"
        return "reason"

    workflow = StateGraph(AgentState)
    workflow.add_node("reason", reason_node)
    workflow.add_node("act", act_node)
    workflow.add_edge(START, "act" if resume_state is not None else "reason")
    workflow.add_conditional_edges("reason", route_after_reason, {"act": "act", "end": END})
    workflow.add_conditional_edges("act", route_after_act, {"reason": "reason", "end": END})
    graph = workflow.compile()

    initial_state: AgentState = {
        "messages": initial_messages,
        "steps": [],
        "tool_rounds": 0,
        "llm_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
        "final_answer": "",
        "error": None,
        "planned_calls": [],
        "pending_approval": None,
        "approval_decisions": {},
        "pending_images": [],
    }
    if resume_state:
        initial_state.update(resume_state)  # type: ignore[typeddict-item]
        initial_state["pending_approval"] = None
        initial_state["approval_decisions"] = dict(approval_decisions or {})

    try:
        final_state = await graph.ainvoke(
            initial_state,
            config={
                "recursion_limit": (
                    UNLIMITED_STEP_RECURSION_LIMIT
                    if unlimited_steps
                    else max(10, 2 * agent.max_steps + 8)
                )
            },
        )
    except Exception as exc:
        logger.exception("LangGraph execution crashed")
        elapsed = int((time.perf_counter() - started_total) * 1000)
        message = "توقف محرّك التنفيذ بشكل غير متوقع. حاول مرة أخرى، وإذا استمرت المشكلة راجع سجل الخادم."
        return AgentExecutionResult(
            status="failed",
            error=message,
            steps=[
                _trace(
                    kind="error",
                    title="خطأ في محرّك التنفيذ",
                    detail=message,
                    status="error",
                    duration_ms=elapsed,
                    step_index=0,
                    meta={"error_type": type(exc).__name__},
                )
            ],
            duration_ms=elapsed,
        )

    elapsed_total = int((time.perf_counter() - started_total) * 1000)
    steps: list[dict[str, Any]] = list(final_state.get("steps", []))
    error = final_state.get("error")

    if error:
        return AgentExecutionResult(
            status="failed",
            final_output="",
            error=error,
            steps=steps,
            llm_calls=final_state.get("llm_calls", 0),
            tool_calls=final_state.get("tool_calls", 0),
            input_tokens=final_state.get("input_tokens", 0),
            output_tokens=final_state.get("output_tokens", 0),
            cost_usd=round(final_state.get("cost_usd", 0.0), 8),
            duration_ms=elapsed_total,
        )

    pending = final_state.get("pending_approval")
    if pending:
        pending_model = _pending_approval_model(pending)
        internal_state = {
            "messages": final_state.get("messages", []),
            "steps": steps,
            "tool_rounds": final_state.get("tool_rounds", 0),
            "planned_calls": final_state.get("planned_calls", []),
            "pending_images": final_state.get("pending_images", []),
            "llm_calls": final_state.get("llm_calls", 0),
            "tool_calls": final_state.get("tool_calls", 0),
            "input_tokens": final_state.get("input_tokens", 0),
            "output_tokens": final_state.get("output_tokens", 0),
            "cost_usd": final_state.get("cost_usd", 0.0),
            "final_answer": final_state.get("final_answer", ""),
            "error": None,
        }
        return AgentExecutionResult(
            status="awaiting_approval",
            final_output="",
            error=None,
            steps=steps,
            llm_calls=final_state.get("llm_calls", 0),
            tool_calls=final_state.get("tool_calls", 0),
            input_tokens=final_state.get("input_tokens", 0),
            output_tokens=final_state.get("output_tokens", 0),
            cost_usd=round(final_state.get("cost_usd", 0.0), 8),
            duration_ms=elapsed_total,
            pending_approval=pending_model.model_dump(),
            internal_state=internal_state,
        )

    final_answer = final_state.get("final_answer", "").strip()
    steps.append(
        _trace(
            kind="final",
            title="اكتملت المهمة",
            detail="تم توليد الإجابة النهائية وحفظ أثر التنفيذ في السجل.",
            status="success",
            duration_ms=elapsed_total,
            step_index=len(steps),
        )
    )
    return AgentExecutionResult(
        status="completed",
        final_output=final_answer,
        error=None,
        steps=steps,
        llm_calls=final_state.get("llm_calls", 0),
        tool_calls=final_state.get("tool_calls", 0),
        input_tokens=final_state.get("input_tokens", 0),
        output_tokens=final_state.get("output_tokens", 0),
        cost_usd=round(final_state.get("cost_usd", 0.0), 8),
        duration_ms=elapsed_total,
    )
