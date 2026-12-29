"""المخططات المشتركة بين الواجهة البرمجية والمحرّك."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_OUTPUT_TOKENS = 32768

AgentColor = Literal["teal", "amber", "violet", "rose", "sky", "lime"]
AgentIcon = Literal[
    "search", "bar-chart", "file-text", "bot", "sparkles", "database", "calculator", "briefcase"
]


class SkillBase(BaseModel):
    id: str = Field(min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=10, max_length=400)
    version: str = Field(default="1.0.0", min_length=1, max_length=20)
    category: str = Field(default="عام", min_length=1, max_length=40)
    color: AgentColor = "teal"
    icon: AgentIcon = "sparkles"
    instructions: str = Field(min_length=30, max_length=4000)
    required_tools: list[str] = Field(default_factory=list, max_length=8)
    examples: list[str] = Field(default_factory=list, max_length=5)
    tags: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("id", "name", "description", "version", "category", "instructions", mode="before")
    @classmethod
    def _strip(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("required_tools")
    @classmethod
    def _clean_tools(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
        return seen

    @field_validator("examples", "tags")
    @classmethod
    def _clean_text_list(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
        return seen


class AgentBase(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=240)
    # تعليمات النظام اختيارية؛ عند تركها فارغة يستخدم «وكيل» توجيهاً عاماً عربياً مناسباً.
    instructions: str = Field(default="", max_length=8000)
    provider: str = Field(default="demo", max_length=40)
    model: str = Field(default="demo-agent", max_length=120)
    tools: list[str] = Field(default_factory=list, max_length=12)
    skills: list[str] = Field(default_factory=list, max_length=12)
    max_steps: int = Field(default=6, ge=1, le=12)
    # عند التفعيل لا يفرض التطبيق حداً على جولات الأدوات؛ الحد العملي هو سياق النموذج نفسه.
    unlimited_steps: bool = False
    # سقف رموز الإخراج لكل استدعاء؛ صفر يعني استخدام السقف التلقائي للمزوّد والنموذج.
    max_output_tokens: int = Field(default=0, ge=0, le=MAX_OUTPUT_TOKENS)
    memory_enabled: bool = True
    memory_window: int = Field(default=3, ge=0, le=10)
    # عند التفعيل تُمرَّر جميع مهام الوكيل الناجحة دون حد من التطبيق (يحدّه سياق النموذج).
    unlimited_memory: bool = False
    color: AgentColor = "teal"
    icon: AgentIcon = "sparkles"

    @field_validator("name", "description", "instructions", "provider", "model")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("tools", "skills")
    @classmethod
    def _unique_names(cls, value: list[str]) -> list[str]:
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
    instructions: str | None = Field(default=None, max_length=8000)
    provider: str | None = Field(default=None, max_length=40)
    model: str | None = Field(default=None, max_length=120)
    tools: list[str] | None = Field(default=None, max_length=12)
    skills: list[str] | None = Field(default=None, max_length=12)
    max_steps: int | None = Field(default=None, ge=1, le=12)
    unlimited_steps: bool | None = None
    max_output_tokens: int | None = Field(default=None, ge=0, le=MAX_OUTPUT_TOKENS)
    memory_enabled: bool | None = None
    memory_window: int | None = Field(default=None, ge=0, le=10)
    unlimited_memory: bool | None = None
    color: AgentColor | None = None
    icon: AgentIcon | None = None

    @field_validator("name", "description", "instructions", "provider", "model")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("tools", "skills")
    @classmethod
    def _unique_names(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: list[str] = []
        for item in value:
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
        return seen


class AgentOut(AgentBase):
    id: str
    created_at: str
    updated_at: str
    runs_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class AttachmentOut(BaseModel):
    id: str
    filename: str
    kind: str
    mime_type: str = ""
    size_bytes: int = 0
    char_count: int = 0
    truncated: bool = False
    width: int = 0
    height: int = 0
    created_at: str


class RunCreate(BaseModel):
    agent_id: str = Field(min_length=1, max_length=80)
    task: str = Field(default="", max_length=4000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("task")
    @classmethod
    def _strip_task(cls, value: str) -> str:
        return value.strip()

    @field_validator("attachment_ids")
    @classmethod
    def _clean_attachment_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            candidate = (item or "").strip()
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("معرّف المرفق غير صالح")
            if candidate not in cleaned:
                cleaned.append(candidate)
        return cleaned

    @model_validator(mode="after")
    def _validate_task_or_attachments(self) -> "RunCreate":
        if not self.task and not self.attachment_ids:
            raise ValueError("نص المهمة مطلوب")
        if not self.task:
            self.task = "لخّص الملفات المرفقة وحلّل محتواها."
        return self


class ChatOrchestrationCreate(BaseModel):
    """طلب تنسيق متعدد الوكلاء من صفحة المحادثة: الوكيل النشط منسّق والفريق أعضاء مختارون."""

    supervisor_id: str = Field(min_length=1, max_length=80)
    member_ids: list[str] = Field(min_length=1, max_length=10)
    task: str = Field(default="", max_length=4000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("task")
    @classmethod
    def _strip_orchestration_task(cls, value: str) -> str:
        return value.strip()

    @field_validator("member_ids")
    @classmethod
    def _clean_orchestration_members(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            candidate = (item or "").strip()
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("معرّف الوكيل غير صالح")
            if candidate not in cleaned:
                cleaned.append(candidate)
        if not cleaned:
            raise ValueError("اختر وكيلاً واحداً على الأقل للعمل مع الوكيل النشط")
        return cleaned

    @field_validator("attachment_ids")
    @classmethod
    def _clean_orchestration_attachments(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            candidate = (item or "").strip()
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("معرّف المرفق غير صالح")
            if candidate not in cleaned:
                cleaned.append(candidate)
        return cleaned

    @model_validator(mode="after")
    def _validate_orchestration_task(self) -> "ChatOrchestrationCreate":
        if not self.task and not self.attachment_ids:
            raise ValueError("نص المهمة مطلوب")
        if not self.task:
            self.task = "لخّص الملفات المرفقة وحلّل محتواها."
        return self


class PendingApprovalOut(BaseModel):
    tool_call_id: str = ""
    tool_name: str
    tool_title: str
    integration_id: str
    integration_name: str
    integration_kind: str
    # المجلد الفعلي الذي ستعمل عليه أدوات الملفات المحلية (لا يظهر للأدوات الخارجية).
    files_dir: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str
    requested_at: str


class RunFeedbackOut(BaseModel):
    rating: Literal[1, -1]
    note: str = ""
    updated_at: str = ""


class RunFeedbackIn(BaseModel):
    rating: Literal[1, -1]
    note: str = Field(default="", max_length=500)

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        return value.strip()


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
    # مشتق من خطوات التنفيذ: هل وصل الرد النهائي إلى سقف رموز الإخراج؟
    output_truncated: bool = False
    # يكون ممتلئاً عندما تتوقف المهمة بانتظار موافقة المستخدم على أداة خارجية حساسة أو أداة كتابة ملفات محلية.
    pending_approval: PendingApprovalOut | None = None
    # تقييم جودة الإجابة من المستخدم (المرحلة الخامسة).
    feedback: RunFeedbackOut | None = None
    # ربط التنفيذ بتدفق متعدد الوكلاء (المرحلة السادسة) عند تشغيله كمهمة فرعية.
    workflow_run_id: int | None = None
    workflow_step_index: int | None = None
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
    suggested_models: list[str] = Field(default_factory=list)
    key_hint_ar: str = ""
    key_source: Literal["app", "env"] | None = None
    key_masked: str = ""
    base_url: str = ""
    custom_models: list[str] = Field(default_factory=list)
    saved_in_app: bool = False
    supports_base_url: bool = False
    supports_custom_models: bool = False
    output_limits: dict[str, int] = Field(default_factory=dict)


class ProviderSettingsIn(BaseModel):
    """إعدادات اتصال المزوّد التي يدخلها المستخدم من داخل التطبيق."""

    api_key: str | None = Field(default=None, max_length=512)
    base_url: str | None = Field(default=None, max_length=500)
    custom_models: list[str] | None = Field(default=None, max_length=64)


class ProviderTestOut(BaseModel):
    ok: bool
    message: str
    latency_ms: int = 0
    available_models: list[str] = Field(default_factory=list)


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
    # أدوات التكاملات الخارجية (MCP / REST)؛ الأدوات الأصلية تبقى source=builtin.
    source: Literal["builtin", "mcp", "rest"] = "builtin"
    integration_id: str | None = None
    integration_name: str | None = None
    requires_approval: bool = False


class IntegrationToolOut(BaseModel):
    name: str
    slug: str
    runtime_name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = True


class IntegrationOut(BaseModel):
    id: str
    name: str
    description: str = ""
    kind: Literal["mcp", "rest"]
    endpoint: str
    auth_type: Literal["none", "bearer", "header", "oauth"] = "none"
    auth_header: str = ""
    has_auth_secret: bool = False
    auth_secret_masked: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    oauth_connected: bool = False
    oauth_has_refresh_token: bool = False
    oauth_client_id: str = ""
    oauth_has_client_secret: bool = False
    oauth_client_source: str = ""
    oauth_token_expires_at: str | None = None
    oauth_scope: str = ""
    rest_method: str = "GET"
    tool_name: str = ""
    tool_description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    approval_required: bool = True
    enabled: bool = True
    tools: list[IntegrationToolOut] = Field(default_factory=list)
    tools_count: int = 0
    last_status: Literal["untested", "connected", "error"] = "untested"
    last_error: str = ""
    last_tested_at: str | None = None
    created_at: str
    updated_at: str


class IntegrationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=400)
    kind: Literal["mcp", "rest"]
    endpoint: str = Field(min_length=8, max_length=500)
    auth_type: Literal["none", "bearer", "header", "oauth"] = "none"
    auth_header: str = Field(default="X-API-Key", max_length=80)
    auth_secret: str | None = Field(default=None, max_length=2048)
    oauth_client_id: str = Field(default="", max_length=512)
    oauth_client_secret: str | None = Field(default=None, max_length=2048)
    headers: dict[str, str] = Field(default_factory=dict)
    rest_method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    tool_name: str = Field(default="", max_length=48)
    tool_description: str = Field(default="", max_length=600)
    input_schema: dict[str, Any] | None = None
    approval_required: bool = True
    enabled: bool = True


class IntegrationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=400)
    endpoint: str | None = Field(default=None, min_length=8, max_length=500)
    auth_type: Literal["none", "bearer", "header", "oauth"] | None = None
    auth_header: str | None = Field(default=None, max_length=80)
    auth_secret: str | None = Field(default=None, max_length=2048)
    clear_auth_secret: bool = False
    oauth_client_id: str | None = Field(default=None, max_length=512)
    oauth_client_secret: str | None = Field(default=None, max_length=2048)
    clear_oauth_client_secret: bool = False
    headers: dict[str, str] | None = None
    rest_method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] | None = None
    tool_name: str | None = Field(default=None, max_length=48)
    tool_description: str | None = Field(default=None, max_length=600)
    input_schema: dict[str, Any] | None = None
    approval_required: bool | None = None
    enabled: bool | None = None


class IntegrationTestOut(BaseModel):
    ok: bool
    message: str
    latency_ms: int = 0
    tools: list[IntegrationToolOut] = Field(default_factory=list)
    tools_count: int = 0


class OAuthStartIn(BaseModel):
    """خيارات بدء ربط حساب MCP عبر المتصفح."""

    open_browser: bool = True
    return_origin: str = Field(default="", max_length=500)


class OAuthStartOut(BaseModel):
    integration_id: str
    state: str
    status: Literal["pending"] = "pending"
    authorization_url: str
    redirect_uri: str
    expires_in: int
    browser_opened: bool = False


class OAuthStatusOut(BaseModel):
    integration_id: str
    state: str | None = None
    status: Literal["idle", "pending", "exchanging", "success", "error", "cancelled"] = "idle"
    message: str = ""
    authorization_url: str | None = None


class RunApprovalIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)


class SkillOut(SkillBase):
    source_file: str


class SkillLoadErrorOut(BaseModel):
    file: str
    message: str


class SkillCatalogOut(BaseModel):
    items: list[SkillOut]
    errors: list[SkillLoadErrorOut] = Field(default_factory=list)
    count: int = 0
    loaded_at: str


class DocumentOut(BaseModel):
    id: str
    filename: str
    title: str
    kind: Literal["pdf", "csv"]
    mime_type: str = ""
    size_bytes: int = 0
    char_count: int = 0
    chunk_count: int = 0
    page_count: int = 0
    row_count: int = 0
    status: str = "ready"
    embedding_model: str = ""
    created_at: str
    updated_at: str


class DocumentSearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=8)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("نص البحث مطلوب")
        return value


class DocumentSearchResult(BaseModel):
    citation: str
    document_id: str
    document: str
    title: str
    location: str = ""
    page: int | None = None
    row_start: int | None = None
    row_end: int | None = None
    content: str
    score: float


class DocumentSearchOut(BaseModel):
    query: str
    result_count: int = 0
    results: list[DocumentSearchResult] = Field(default_factory=list)
    notice: str = ""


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


class MonitoringTotalsOut(BaseModel):
    runs_count: int = 0
    completed_count: int = 0
    failed_count: int = 0
    awaiting_count: int = 0
    success_rate: float = 0.0
    avg_duration_ms: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0


class MonitoringQualityOut(BaseModel):
    rated_count: int = 0
    positive_count: int = 0
    negative_count: int = 0
    satisfaction_rate: float = 0.0
    truncated_count: int = 0
    truncated_rate: float = 0.0
    tool_errors: int = 0
    tool_error_rate: float = 0.0
    approvals_approved: int = 0
    approvals_rejected: int = 0
    pending_approvals: int = 0


class DailyMetricOut(BaseModel):
    date: str
    runs: int = 0
    completed: int = 0
    failed: int = 0
    awaiting: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    avg_duration_ms: int = 0


class AgentMetricOut(BaseModel):
    agent_id: str
    agent_name: str
    runs: int = 0
    completed: int = 0
    failed: int = 0
    success_rate: float = 0.0
    avg_duration_ms: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    tool_calls: int = 0
    rated_count: int = 0
    positive_count: int = 0
    negative_count: int = 0
    satisfaction_rate: float = 0.0


class ProviderMetricOut(BaseModel):
    provider: str
    model: str
    runs: int = 0
    completed: int = 0
    failed: int = 0
    success_rate: float = 0.0
    total_tokens: int = 0
    cost_usd: float = 0.0
    avg_duration_ms: int = 0


class ToolUsageMetricOut(BaseModel):
    tool: str
    calls: int = 0
    errors: int = 0
    avg_duration_ms: int = 0


class RecentFeedbackOut(BaseModel):
    run_id: int
    agent_name: str
    task: str
    rating: Literal[1, -1]
    note: str = ""
    updated_at: str = ""


class RecentFailureOut(BaseModel):
    run_id: int
    agent_name: str
    task: str
    error: str = ""
    created_at: str = ""


class MetricsSnapshotOut(BaseModel):
    id: int
    captured_at: str
    window_hours: int = 24
    source: str = "scheduled"
    runs_count: int = 0
    completed_count: int = 0
    failed_count: int = 0
    awaiting_count: int = 0
    success_rate: float = 0.0
    avg_duration_ms: int = 0
    total_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    truncated_count: int = 0
    rated_count: int = 0
    positive_count: int = 0
    negative_count: int = 0
    satisfaction_rate: float = 0.0


class MonitoringOverviewOut(BaseModel):
    generated_at: str
    range_days: int = 14
    totals: MonitoringTotalsOut = Field(default_factory=MonitoringTotalsOut)
    quality: MonitoringQualityOut = Field(default_factory=MonitoringQualityOut)
    daily: list[DailyMetricOut] = Field(default_factory=list)
    agents: list[AgentMetricOut] = Field(default_factory=list)
    providers: list[ProviderMetricOut] = Field(default_factory=list)
    tools: list[ToolUsageMetricOut] = Field(default_factory=list)
    recent_feedback: list[RecentFeedbackOut] = Field(default_factory=list)
    recent_failures: list[RecentFailureOut] = Field(default_factory=list)
    snapshots: list[MetricsSnapshotOut] = Field(default_factory=list)


class LangfuseSettingsOut(BaseModel):
    enabled: bool = False
    configured: bool = False
    host: str = "https://cloud.langfuse.com"
    public_key: str = ""
    has_secret_key: bool = False
    secret_key_masked: str = ""
    saved_in_app: bool = False
    source: Literal["app", "env", "none"] = "none"
    exported_count: int = 0
    failed_count: int = 0
    pending_export_count: int = 0
    last_export_at: str | None = None


class LangfuseSettingsIn(BaseModel):
    enabled: bool = False
    host: str = Field(default="https://cloud.langfuse.com", max_length=500)
    public_key: str = Field(default="", max_length=256)
    secret_key: str | None = Field(default=None, max_length=512)

    @field_validator("host", "public_key", "secret_key")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()


class LangfuseTestOut(BaseModel):
    ok: bool
    message: str
    latency_ms: int = 0


class LangfuseExportOut(BaseModel):
    attempted: int = 0
    exported: int = 0
    failed: int = 0
    errors: list[str] = Field(default_factory=list)
    message: str = ""


# ------------------------- التدفقات متعددة الوكلاء (المرحلة السادسة) -------------------------


class WorkflowMemberOut(BaseModel):
    """ملخص وكيل مشارك في تدفق (للعرض في بطاقات التدفق دون كشف التعليمات الكاملة)."""

    id: str
    name: str
    description: str = ""
    provider: str = ""
    model: str = ""
    icon: AgentIcon = "bot"
    color: AgentColor = "teal"


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=240)
    supervisor_id: str = Field(min_length=1, max_length=80)
    member_ids: list[str] = Field(min_length=1, max_length=5)
    max_subtasks: int = Field(default=4, ge=1, le=6)

    @field_validator("name", "description", "supervisor_id")
    @classmethod
    def _strip_workflow_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("member_ids")
    @classmethod
    def _clean_member_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            candidate = (item or "").strip()
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("معرّف الوكيل في الفريق غير صالح")
            if candidate not in cleaned:
                cleaned.append(candidate)
        if not cleaned:
            raise ValueError("اختر وكيلاً واحداً على الأقل ضمن فريق التنفيذ")
        return cleaned


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=60)
    description: str | None = Field(default=None, max_length=240)
    supervisor_id: str | None = Field(default=None, min_length=1, max_length=80)
    member_ids: list[str] | None = Field(default=None, min_length=1, max_length=5)
    max_subtasks: int | None = Field(default=None, ge=1, le=6)

    @field_validator("name", "description", "supervisor_id")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("member_ids")
    @classmethod
    def _clean_optional_member_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            candidate = (item or "").strip()
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("معرّف الوكيل في الفريق غير صالح")
            if candidate not in cleaned:
                cleaned.append(candidate)
        if not cleaned:
            raise ValueError("اختر وكيلاً واحداً على الأقل ضمن فريق التنفيذ")
        return cleaned


class WorkflowOut(BaseModel):
    id: str
    name: str
    description: str = ""
    supervisor_id: str
    supervisor_name: str
    supervisor: WorkflowMemberOut | None = None
    member_ids: list[str] = Field(default_factory=list)
    members: list[WorkflowMemberOut] = Field(default_factory=list)
    max_subtasks: int = 4
    runs_count: int = 0
    last_run_status: str | None = None
    created_at: str
    updated_at: str


class WorkflowRunCreate(BaseModel):
    task: str = Field(min_length=1, max_length=4000)

    @field_validator("task")
    @classmethod
    def _strip_workflow_task(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("نص المهمة مطلوب لتشغيل التدفق")
        return value


class WorkflowTaskPlanOut(BaseModel):
    index: int
    title: str
    subtask: str
    agent_id: str
    agent_name: str
    rationale: str = ""
    status: Literal["pending", "awaiting_approval", "completed", "failed"] = "pending"
    run_id: int | None = None
    output: str = ""
    error: str | None = None


class WorkflowRunOut(BaseModel):
    id: int
    workflow_id: str
    workflow_name: str
    origin: Literal["workflow", "chat"] = "workflow"
    supervisor_id: str
    supervisor_name: str
    task: str
    status: Literal["running", "completed", "failed", "awaiting_approval"] = "running"
    stage: str = ""
    final_output: str = ""
    error: str | None = None
    plan: list[WorkflowTaskPlanOut] = Field(default_factory=list)
    total_steps: int = 0
    completed_steps: int = 0
    current_step_index: int = 0
    pending_run_id: int | None = None
    pending_step_index: int | None = None
    pending_approval: PendingApprovalOut | None = None
    resumable: bool = False
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    created_at: str
    updated_at: str


class HistoryItemOut(BaseModel):
    """عنصر موحّد في سجل التنفيذ: تنفيذ وكيل عادي أو مهمة تنسيق متعدد الوكلاء."""

    kind: Literal["run", "orchestration"]
    id: int
    task: str
    status: str
    agent_id: str
    agent_name: str
    created_at: str
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0
    provider: str = ""
    model: str = ""
    member_count: int = 0
    total_steps: int = 0
    completed_steps: int = 0


class HistoryListOut(BaseModel):
    items: list[HistoryItemOut]
    total: int
    limit: int
    offset: int


# ------------------------- مجموعات التقييم واختبارات الانحدار -------------------------


class EvaluationCaseIn(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    task: str = Field(min_length=1, max_length=2000)
    expected_keywords: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("id", "task")
    @classmethod
    def _strip_case_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("expected_keywords")
    @classmethod
    def _clean_keywords(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            candidate = " ".join((item or "").split())
            if not candidate:
                continue
            if len(candidate) > 80:
                raise ValueError("الكلمة المفتاحية طويلة جداً (الحد 80 حرفاً)")
            if candidate not in cleaned:
                cleaned.append(candidate)
        return cleaned


class EvaluationCaseOut(BaseModel):
    id: str
    task: str
    expected_keywords: list[str] = Field(default_factory=list)


class EvaluationSetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)
    target_type: Literal["workflow", "agent"] = "workflow"
    target_id: str = Field(min_length=1, max_length=80)
    cases: list[EvaluationCaseIn] = Field(min_length=1, max_length=20)

    @field_validator("name", "description", "target_id")
    @classmethod
    def _strip_eval_text(cls, value: str) -> str:
        return value.strip()


class EvaluationSetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    target_type: Literal["workflow", "agent"] | None = None
    target_id: str | None = Field(default=None, min_length=1, max_length=80)
    cases: list[EvaluationCaseIn] | None = Field(default=None, min_length=1, max_length=20)

    @field_validator("name", "description", "target_id")
    @classmethod
    def _strip_optional_eval_text(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value


class EvaluationSetOut(BaseModel):
    id: str
    name: str
    description: str = ""
    target_type: Literal["workflow", "agent"]
    target_id: str
    target_name: str
    cases: list[EvaluationCaseOut] = Field(default_factory=list)
    baseline_run_id: int | None = None
    runs_count: int = 0
    latest_run_id: int | None = None
    latest_pass_rate: float | None = None
    latest_avg_score: float | None = None
    baseline_pass_rate: float | None = None
    latest_regressions: int = 0
    latest_improvements: int = 0
    last_run_at: str | None = None
    created_at: str
    updated_at: str


class EvaluationCaseResultOut(BaseModel):
    case_id: str
    task: str
    expected_keywords: list[str] = Field(default_factory=list)
    passed: bool = False
    score: float = 0.0
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    status: str = "failed"
    error: str | None = None
    output_excerpt: str = ""
    workflow_run_id: int | None = None
    agent_run_id: int | None = None
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    regression: Literal["baseline", "regression", "improvement", "unchanged", "new"] = "new"


class EvaluationRegressionOut(BaseModel):
    has_baseline: bool = False
    baseline_run_id: int | None = None
    baseline_pass_rate: float | None = None
    pass_rate_delta: float = 0.0
    avg_score_delta: float = 0.0
    regressions: int = 0
    improvements: int = 0
    unchanged: int = 0
    new_cases: int = 0
    has_regressions: bool = False


class EvaluationRunOut(BaseModel):
    id: int
    set_id: str
    set_name: str
    target_type: Literal["workflow", "agent"]
    target_id: str
    target_name: str
    results: list[EvaluationCaseResultOut] = Field(default_factory=list)
    passed_count: int = 0
    total_count: int = 0
    pass_rate: float = 0.0
    avg_score: float = 0.0
    total_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    is_baseline: bool = False
    regression: EvaluationRegressionOut = Field(default_factory=EvaluationRegressionOut)
    created_at: str


class StorageOut(BaseModel):
    """المسارات الفعلية التي تستخدمها أدوات الملفات المحلية على هذا الجهاز."""

    files_dir: str
    backups_dir: str
    screenshots_dir: str
    documents_dir: str
    skills_dir: str
    db_path: str
    business_db_path: str
    app_data_dir: str
    is_desktop: bool
    defaults: dict[str, str] = Field(default_factory=dict)
    customized: list[str] = Field(default_factory=list)


class StorageSettingsIn(BaseModel):
    """تعديل مواقع مجلدات مساحة العمل؛ الحقل الفارغ أو null يعيده إلى الافتراضي."""

    files_dir: str | None = Field(default=None, max_length=600)
    backups_dir: str | None = Field(default=None, max_length=600)
    screenshots_dir: str | None = Field(default=None, max_length=600)
    documents_dir: str | None = Field(default=None, max_length=600)
    skills_dir: str | None = Field(default=None, max_length=600)


class StorageOpenIn(BaseModel):
    target: Literal[
        "files_dir",
        "backups_dir",
        "screenshots_dir",
        "documents_dir",
        "skills_dir",
        "db_path",
        "business_db_path",
        "app_data_dir",
    ]


class StorageOpenOut(BaseModel):
    target: str
    path: str
    message: str


class UpdateCheckOut(BaseModel):
    """نتيجة فحص تحديثات التطبيق من GitHub Releases دون أي أسرار."""

    current_version: str
    latest_version: str | None = None
    update_available: bool = False
    release_url: str | None = None
    release_name: str | None = None
    release_notes: str = ""
    published_at: str | None = None
    asset_name: str | None = None
    asset_size: int = 0
    has_checksum: bool = False
    asset_url: str | None = None
    checksum_url: str | None = None
    install_supported: bool = False
    checked_at: str
    error: str | None = None


class UpdateInstallOut(BaseModel):
    status: Literal["started"] = "started"
    version: str
    sha256: str
    message: str
