"""خدمات التطبيق: تنفيذ مهمة وكيل وحفظ نتيجتها في السجل."""
from __future__ import annotations

from .repositories import create_run, get_agent, get_recent_memory_runs
from .runtime import execute_agent
from .schemas import RunOut


class AgentNotFoundError(Exception):
    def __init__(self, message: str = "الوكيل المطلوب غير موجود.") -> None:
        super().__init__(message)
        self.message = message


async def execute_and_record(agent_id: str, task: str) -> RunOut:
    """يشغّل الوكيل عبر LangGraph ثم يحفظ أثر التنفيذ كاملاً، ناجحاً كان أو فاشلاً."""
    agent = get_agent(agent_id)
    if agent is None:
        raise AgentNotFoundError()
    memory_runs = []
    if agent.memory_enabled and agent.memory_window > 0:
        memory_runs = get_recent_memory_runs(agent.id, agent.memory_window)
    result = await execute_agent(agent, task, memory_runs=memory_runs)
    return create_run(
        agent=agent,
        task=task,
        status=result.status,
        final_output=result.final_output,
        error=result.error,
        steps=result.steps,
        llm_calls=result.llm_calls,
        tool_calls=result.tool_calls,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=result.cost_usd,
        duration_ms=result.duration_ms,
    )
