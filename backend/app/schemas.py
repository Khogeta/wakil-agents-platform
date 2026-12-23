"""المخططات المشتركة بين الواجهة البرمجية والمحرّك."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AgentColor = Literal["teal", "amber", "violet", "rose", "sky", "lime"]
AgentIcon = Literal[
    "search", "bar-chart", "file-text", "bot", "sparkles", "database", "calculator", "briefcase"
]


class AgentBase(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=240)
    instructions: str = Field(min_length=10, max_length=8000)
    provider: str = Field(default="demo", max_length=40)
    model: str = Field(default="demo-agent", max_length=120)
    tools: list[str] = Field(default_factory=list, max_length=12)
    max_steps: int = Field(default=6, ge=1, le=12)
    memory_enabled: bool = True
    memory_window: int = Field(default=3, ge=0, le=10)
    color: AgentColor = "teal"
    icon: AgentIcon = "sparkles"

    @field_validator("name", "description", "instructions", "provider", "model")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("tools")
    @classmethod
    def _unique_tools(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
        return seen


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=60)
    description: str | None = Field(default=None, max_length=240)
    instructions: str | None = Field(default=None, min_length=10, max_length=8000)
    provider: str | None = Field(default=None, max_length=40)
    model: str | None = Field(default=None, max_length=120)
    tools: list[str] | None = Field(default=None, max_length=12)
    max_steps: int | None = Field(default=None, ge=1, le=12)
    memory_enabled: bool | None = None
    memory_window: int | None = Field(default=None, ge=0, le=10)
    color: AgentColor | None = None
    icon: AgentIcon | None = None


class AgentOut(AgentBase):
    id: str
    created_at: str
    updated_at: str
    runs_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class RunCreate(BaseModel):
    agent_id: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=4000)

    @field_validator("task")
    @classmethod
    def _strip_task(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("نص المهمة مطلوب")
        return value


class RunOut(BaseModel):
    id: int
    agent_id: str
    agent_name: str
    task: str
    status: str
    final_output: str = ""
    error: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    provider: str = "demo"
    model: str = "demo-agent"
    created_at: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class RunListOut(BaseModel):
    items: list[RunOut]
    total: int
    limit: int
    offset: int


class ProviderOut(BaseModel):
    id: str
    title_ar: str
    description_ar: str
    configured: bool
    requires_key: bool
    is_demo: bool = False
    models: list[str]
    key_hint_ar: str = ""


class ToolOut(BaseModel):
    name: str
    title_ar: str
    description_ar: str
    category_ar: str
    permission_ar: str
    risk_ar: str
    example_ar: str
    parameters: dict[str, Any]
    enabled: bool = True


class StatsOut(BaseModel):
    agents_count: int
    runs_count: int
    completed_count: int
    failed_count: int
    success_rate: float
    avg_duration_ms: int
    llm_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float


class HealthOut(BaseModel):
    status: str
    app: str
    version: str
    database: str
    demo_ready: bool
