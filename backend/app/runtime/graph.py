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
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..schemas import AgentOut, RunOut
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
}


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
    return "نُفِّذت الأداة وأُعيدت نتيجتها إلى النموذج."


async def execute_agent(
    agent: AgentOut,
    task: str,
    *,
    memory_runs: list[RunOut] | None = None,
) -> AgentExecutionResult:
    """ينفّذ مهمة واحدة عبر مخطط LangGraph ويعيد نتيجة كاملة قابلة للتخزين والعرض."""
    started_total = time.perf_counter()
    registry = get_registry()
    tools: list[BaseTool] = registry.resolve(agent.tools)
    tool_map: dict[str, BaseTool] = {tool.name: tool for tool in tools}
    tool_schemas = registry.openai_schemas(agent.tools)
    output_limit = output_token_limit(agent.provider, agent.model, agent.max_output_tokens)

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
        tools,
        _memory_block(memory_runs or [], agent),
        skills=mounted_skills,
    )
    initial_messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": task},
    ]

    async def reason_node(state: AgentState) -> AgentState:
        started = time.perf_counter()
        steps = list(state.get("steps", []))
        tool_rounds = state.get("tool_rounds", 0)
        offer_tools = tool_rounds < agent.max_steps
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
            "tool_rounds_limit": agent.max_steps,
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
            serialized_calls = [
                {"id": call.id, "name": call.name, "arguments": call.arguments}
                for call in response.tool_calls
            ]
            assistant_message = {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": serialized_calls,
            }
            names = [tool_map[c.name].title_ar if c.name in tool_map else c.name for c in response.tool_calls]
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
        }

    async def act_node(state: AgentState) -> AgentState:
        assistant_message = state["messages"][-1]
        planned_calls = assistant_message.get("tool_calls") or []
        new_messages: list[dict[str, Any]] = []
        steps = list(state.get("steps", []))
        tool_calls_total = state.get("tool_calls", 0)

        for call in planned_calls:
            started = time.perf_counter()
            name = str(call.get("name") or "")
            arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
            tool = tool_map.get(name)
            title = tool.title_ar if tool else TOOL_TITLES_FALLBACK.get(name, "أداة غير معروفة")
            envelope: dict[str, Any]
            status = "success"
            detail: str
            if tool is None:
                error = f"الأداة «{name}» غير متاحة لهذا الوكيل أو غير مسجّلة في سجل الأدوات."
                envelope = {"ok": False, "error": error}
                status = "error"
                detail = error
            else:
                try:
                    data = await tool.execute(arguments)
                    envelope = {"ok": True, "data": _compact_tool_data(name, data)}
                    detail = _tool_outcome_detail(tool, data)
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
            new_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(call.get("id") or ""),
                    "name": name,
                    "content": content,
                }
            )
            tool_calls_total += 1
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
                    meta={"outcome": status},
                )
            )

        return {
            "messages": [*state["messages"], *new_messages],
            "steps": steps,
            "tool_calls": tool_calls_total,
            "tool_rounds": state.get("tool_rounds", 0) + 1,
        }

    def route_after_reason(state: AgentState) -> str:
        if state.get("error"):
            return "end"
        last_message = state["messages"][-1] if state.get("messages") else {}
        if last_message.get("role") == "assistant" and last_message.get("tool_calls"):
            return "act"
        return "end"

    workflow = StateGraph(AgentState)
    workflow.add_node("reason", reason_node)
    workflow.add_node("act", act_node)
    workflow.add_edge(START, "reason")
    workflow.add_conditional_edges("reason", route_after_reason, {"act": "act", "end": END})
    workflow.add_edge("act", "reason")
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
    }

    try:
        final_state = await graph.ainvoke(
            initial_state,
            config={"recursion_limit": max(10, 2 * agent.max_steps + 8)},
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
            cost_usd=final_state.get("cost_usd", 0.0),
            duration_ms=elapsed_total,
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
