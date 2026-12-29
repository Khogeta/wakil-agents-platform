export type RouteName =
  | "chat"
  | "agents"
  | "history"
  | "monitoring"
  | "tools"
  | "skills"
  | "documents"
  | "providers"
  | "integrations"
  | "settings";

export interface RouteState {
  name: RouteName;
  runId: number | null;
  orchestrationId: number | null;
}

export type AgentColor = "teal" | "amber" | "violet" | "rose" | "sky" | "lime";

export type AgentIconName =
  | "search"
  | "bar-chart"
  | "file-text"
  | "bot"
  | "sparkles"
  | "database"
  | "calculator"
  | "briefcase";

export interface Agent {
  id: string;
  name: string;
  description: string;
  instructions: string;
  provider: string;
  model: string;
  tools: string[];
  skills: string[];
  max_steps: number;
  unlimited_steps: boolean;
  max_output_tokens: number;
  memory_enabled: boolean;
  memory_window: number;
  unlimited_memory: boolean;
  color: AgentColor;
  icon: AgentIconName;
  created_at: string;
  updated_at: string;
  runs_count: number;
}

export interface AgentPayload {
  name: string;
  description: string;
  instructions: string;
  provider: string;
  model: string;
  tools: string[];
  skills: string[];
  max_steps: number;
  unlimited_steps: boolean;
  max_output_tokens: number;
  memory_enabled: boolean;
  memory_window: number;
  unlimited_memory: boolean;
  color: AgentColor;
  icon: AgentIconName;
}

export interface Provider {
  id: string;
  title_ar: string;
  description_ar: string;
  configured: boolean;
  requires_key: boolean;
  is_demo: boolean;
  models: string[];
  suggested_models?: string[];
  key_hint_ar: string;
  key_source: "app" | "env" | null;
  key_masked: string;
  base_url: string;
  custom_models: string[];
  saved_in_app: boolean;
  supports_base_url: boolean;
  supports_custom_models: boolean;
  output_limits?: Record<string, number>;
}

export interface ProviderSettingsPayload {
  api_key?: string;
  base_url?: string;
  custom_models?: string[];
}

export interface ProviderTestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
  available_models: string[];
}

export interface ToolInfo {
  name: string;
  title_ar: string;
  description_ar: string;
  category_ar: string;
  permission_ar: string;
  risk_ar: string;
  example_ar: string;
  parameters: Record<string, unknown>;
  enabled: boolean;
  source?: "builtin" | "mcp" | "rest" | string;
  integration_id?: string | null;
  integration_name?: string | null;
  requires_approval?: boolean;
}

export type IntegrationKind = "mcp" | "rest";
export type IntegrationAuthType = "none" | "bearer" | "header" | "oauth";
export type OAuthFlowStatus = "idle" | "pending" | "exchanging" | "success" | "error" | "cancelled";

export interface IntegrationTool {
  name: string;
  slug: string;
  runtime_name: string;
  description: string;
  parameters: Record<string, unknown>;
  requires_approval: boolean;
}

export interface Integration {
  id: string;
  name: string;
  description: string;
  kind: IntegrationKind;
  endpoint: string;
  auth_type: IntegrationAuthType;
  auth_header: string;
  has_auth_secret: boolean;
  auth_secret_masked: string;
  headers: Record<string, string>;
  oauth_connected: boolean;
  oauth_has_refresh_token: boolean;
  oauth_client_id: string;
  oauth_has_client_secret: boolean;
  oauth_client_source: string;
  oauth_token_expires_at: string | null;
  oauth_scope: string;
  rest_method: string;
  tool_name: string;
  tool_description: string;
  input_schema: Record<string, unknown>;
  approval_required: boolean;
  enabled: boolean;
  tools: IntegrationTool[];
  tools_count: number;
  last_status: "untested" | "connected" | "error" | string;
  last_error: string;
  last_tested_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IntegrationPayload {
  name: string;
  description?: string;
  kind: IntegrationKind;
  endpoint: string;
  auth_type: IntegrationAuthType;
  auth_header?: string;
  auth_secret?: string | null;
  oauth_client_id?: string;
  oauth_client_secret?: string | null;
  headers?: Record<string, string>;
  rest_method?: string;
  tool_name?: string;
  tool_description?: string;
  input_schema?: Record<string, unknown> | null;
  approval_required?: boolean;
  enabled?: boolean;
}

export interface IntegrationUpdatePayload extends Partial<Omit<IntegrationPayload, "kind">> {
  clear_auth_secret?: boolean;
  clear_oauth_client_secret?: boolean;
}

export interface OAuthStartResult {
  integration_id: string;
  state: string;
  status: "pending";
  authorization_url: string;
  redirect_uri: string;
  expires_in: number;
  browser_opened: boolean;
}

export interface OAuthStatus {
  integration_id: string;
  state: string | null;
  status: OAuthFlowStatus;
  message: string;
  authorization_url: string | null;
}

export interface IntegrationTestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
  tools: IntegrationTool[];
  tools_count: number;
}

export interface SkillInfo {
  id: string;
  name: string;
  description: string;
  version: string;
  category: string;
  color: AgentColor;
  icon: AgentIconName;
  instructions: string;
  required_tools: string[];
  examples: string[];
  tags: string[];
  source_file: string;
}

export interface SkillLoadError {
  file: string;
  message: string;
}

export interface SkillCatalog {
  items: SkillInfo[];
  errors: SkillLoadError[];
  count: number;
  loaded_at: string;
}

export interface AttachmentInfo {
  id: string;
  filename: string;
  kind: string;
  mime_type: string;
  size_bytes: number;
  char_count: number;
  truncated: boolean;
  width: number;
  height: number;
  created_at: string;
}

export interface DocumentInfo {
  id: string;
  filename: string;
  title: string;
  kind: "pdf" | "csv";
  mime_type: string;
  size_bytes: number;
  char_count: number;
  chunk_count: number;
  page_count: number;
  row_count: number;
  status: string;
  embedding_model: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentSearchResult {
  citation: string;
  document_id: string;
  document: string;
  title: string;
  location: string;
  page: number | null;
  row_start: number | null;
  row_end: number | null;
  content: string;
  score: number;
}

export interface DocumentSearchResponse {
  query: string;
  result_count: number;
  results: DocumentSearchResult[];
  notice: string;
}

export interface SourceCitation {
  citation: string;
  document_id: string;
  document: string;
  title: string;
  location: string;
  score: number;
  snippet: string;
}

export interface TraceStep {
  index?: number;
  type: "llm" | "tool" | "approval" | "final" | "error" | string;
  title: string;
  detail: string;
  status: "success" | "error" | "info" | "pending" | string;
  duration_ms: number;
  tool?: string;
  input?: Record<string, unknown>;
  output_preview?: string;
  meta?: Record<string, unknown>;
}

export interface PendingApproval {
  tool_call_id: string;
  tool_name: string;
  tool_title: string;
  integration_id: string;
  integration_name: string;
  integration_kind: string;
  files_dir?: string | null;
  arguments: Record<string, unknown>;
  reason: string;
  requested_at: string;
}

export interface RunFeedback {
  rating: 1 | -1;
  note: string;
  updated_at: string;
}

export interface Run {
  id: number;
  agent_id: string;
  agent_name: string;
  task: string;
  status: "completed" | "failed" | "awaiting_approval" | string;
  final_output: string;
  error: string | null;
  steps: TraceStep[];
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  duration_ms: number;
  provider: string;
  model: string;
  output_truncated: boolean;
  pending_approval?: PendingApproval | null;
  feedback?: RunFeedback | null;
  workflow_run_id?: number | null;
  workflow_step_index?: number | null;
  created_at: string;
}

export interface RunList {
  items: Run[];
  total: number;
  limit: number;
  offset: number;
}

export interface HistoryItem {
  kind: "run" | "orchestration";
  id: number;
  task: string;
  status: string;
  agent_id: string;
  agent_name: string;
  created_at: string;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  duration_ms: number;
  provider: string;
  model: string;
  member_count: number;
  total_steps: number;
  completed_steps: number;
}

export interface HistoryList {
  items: HistoryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface MonitoringTotals {
  runs_count: number;
  completed_count: number;
  failed_count: number;
  awaiting_count: number;
  success_rate: number;
  avg_duration_ms: number;
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost_usd: number;
}

export interface MonitoringQuality {
  rated_count: number;
  positive_count: number;
  negative_count: number;
  satisfaction_rate: number;
  truncated_count: number;
  truncated_rate: number;
  tool_errors: number;
  tool_error_rate: number;
  approvals_approved: number;
  approvals_rejected: number;
  pending_approvals: number;
}

export interface DailyMetric {
  date: string;
  runs: number;
  completed: number;
  failed: number;
  awaiting: number;
  tokens: number;
  cost_usd: number;
  avg_duration_ms: number;
}

export interface AgentMetric {
  agent_id: string;
  agent_name: string;
  runs: number;
  completed: number;
  failed: number;
  success_rate: number;
  avg_duration_ms: number;
  total_tokens: number;
  cost_usd: number;
  tool_calls: number;
  rated_count: number;
  positive_count: number;
  negative_count: number;
  satisfaction_rate: number;
}

export interface ProviderMetric {
  provider: string;
  model: string;
  runs: number;
  completed: number;
  failed: number;
  success_rate: number;
  total_tokens: number;
  cost_usd: number;
  avg_duration_ms: number;
}

export interface ToolUsageMetric {
  tool: string;
  calls: number;
  errors: number;
  avg_duration_ms: number;
}

export interface RecentFeedback {
  run_id: number;
  agent_name: string;
  task: string;
  rating: 1 | -1;
  note: string;
  updated_at: string;
}

export interface RecentFailure {
  run_id: number;
  agent_name: string;
  task: string;
  error: string;
  created_at: string;
}

export interface MetricsSnapshot {
  id: number;
  captured_at: string;
  window_hours: number;
  source: string;
  runs_count: number;
  completed_count: number;
  failed_count: number;
  awaiting_count: number;
  success_rate: number;
  avg_duration_ms: number;
  total_tokens: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  llm_calls: number;
  tool_calls: number;
  tool_errors: number;
  truncated_count: number;
  rated_count: number;
  positive_count: number;
  negative_count: number;
  satisfaction_rate: number;
}

export interface MonitoringOverview {
  generated_at: string;
  range_days: number;
  totals: MonitoringTotals;
  quality: MonitoringQuality;
  daily: DailyMetric[];
  agents: AgentMetric[];
  providers: ProviderMetric[];
  tools: ToolUsageMetric[];
  recent_feedback: RecentFeedback[];
  recent_failures: RecentFailure[];
  snapshots: MetricsSnapshot[];
}

export interface LangfuseSettings {
  enabled: boolean;
  configured: boolean;
  host: string;
  public_key: string;
  has_secret_key: boolean;
  secret_key_masked: string;
  saved_in_app: boolean;
  source: "app" | "env" | "none";
  exported_count: number;
  failed_count: number;
  pending_export_count: number;
  last_export_at: string | null;
}

export interface LangfuseSettingsPayload {
  enabled: boolean;
  host: string;
  public_key: string;
  secret_key?: string;
}

export interface LangfuseTestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
}

export interface LangfuseExportResult {
  attempted: number;
  exported: number;
  failed: number;
  errors: string[];
  message: string;
}

export interface Stats {
  agents_count: number;
  runs_count: number;
  completed_count: number;
  failed_count: number;
  success_rate: number;
  avg_duration_ms: number;
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
}

export interface Health {
  status: string;
  app: string;
  version: string;
  database: string;
  demo_ready: boolean;
}

export interface WorkflowMember {
  id: string;
  name: string;
  description: string;
  provider: string;
  model: string;
  icon: AgentIconName;
  color: AgentColor;
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  supervisor_id: string;
  supervisor_name: string;
  supervisor: WorkflowMember | null;
  member_ids: string[];
  members: WorkflowMember[];
  max_subtasks: number;
  runs_count: number;
  last_run_status: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowPayload {
  name: string;
  description: string;
  supervisor_id: string;
  member_ids: string[];
  max_subtasks: number;
}

export type WorkflowRunStatus = "running" | "completed" | "failed" | "awaiting_approval";
export type WorkflowStepStatus = "pending" | "awaiting_approval" | "completed" | "failed";

export interface WorkflowPlanStep {
  index: number;
  title: string;
  subtask: string;
  agent_id: string;
  agent_name: string;
  rationale: string;
  status: WorkflowStepStatus;
  run_id: number | null;
  output: string;
  error: string | null;
}

export interface WorkflowRun {
  id: number;
  workflow_id: string;
  workflow_name: string;
  origin?: "workflow" | "chat" | string;
  supervisor_id: string;
  supervisor_name: string;
  task: string;
  status: WorkflowRunStatus;
  stage: string;
  final_output: string;
  error: string | null;
  plan: WorkflowPlanStep[];
  total_steps: number;
  completed_steps: number;
  current_step_index: number;
  pending_run_id: number | null;
  pending_step_index: number | null;
  pending_approval: PendingApproval | null;
  resumable: boolean;
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  duration_ms: number;
  created_at: string;
  updated_at: string;
}

export type EvaluationTargetType = "workflow" | "agent";

export interface EvaluationCaseInput {
  id?: string;
  task: string;
  expected_keywords: string[];
}

export interface EvaluationCase {
  id: string;
  task: string;
  expected_keywords: string[];
}

export interface EvaluationSet {
  id: string;
  name: string;
  description: string;
  target_type: EvaluationTargetType;
  target_id: string;
  target_name: string;
  cases: EvaluationCase[];
  baseline_run_id: number | null;
  runs_count: number;
  latest_run_id: number | null;
  latest_pass_rate: number | null;
  latest_avg_score: number | null;
  baseline_pass_rate: number | null;
  latest_regressions: number;
  latest_improvements: number;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface EvaluationSetPayload {
  name: string;
  description: string;
  target_type: EvaluationTargetType;
  target_id: string;
  cases: EvaluationCaseInput[];
}

export type RegressionMarker =
  | "baseline"
  | "regression"
  | "improvement"
  | "unchanged"
  | "new";

export interface EvaluationCaseResult {
  case_id: string;
  task: string;
  expected_keywords: string[];
  passed: boolean;
  score: number;
  matched_keywords: string[];
  missing_keywords: string[];
  status: string;
  error: string | null;
  output_excerpt: string;
  workflow_run_id: number | null;
  agent_run_id: number | null;
  duration_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  regression: RegressionMarker;
}

export interface EvaluationRegression {
  has_baseline: boolean;
  baseline_run_id: number | null;
  baseline_pass_rate: number | null;
  pass_rate_delta: number;
  avg_score_delta: number;
  regressions: number;
  improvements: number;
  unchanged: number;
  new_cases: number;
  has_regressions: boolean;
}

export interface EvaluationRun {
  id: number;
  set_id: string;
  set_name: string;
  target_type: EvaluationTargetType;
  target_id: string;
  target_name: string;
  results: EvaluationCaseResult[];
  passed_count: number;
  total_count: number;
  pass_rate: number;
  avg_score: number;
  total_tokens: number;
  cost_usd: number;
  duration_ms: number;
  is_baseline: boolean;
  regression: EvaluationRegression;
  created_at: string;
}

export interface StorageInfo {
  files_dir: string;
  backups_dir: string;
  screenshots_dir: string;
  documents_dir: string;
  skills_dir: string;
  db_path: string;
  business_db_path: string;
  app_data_dir: string;
  is_desktop: boolean;
  defaults: Record<string, string>;
  customized: string[];
}

export interface StorageSettingsPayload {
  files_dir?: string | null;
  backups_dir?: string | null;
  screenshots_dir?: string | null;
  documents_dir?: string | null;
  skills_dir?: string | null;
}

export type StorageOpenTarget =
  | "files_dir"
  | "backups_dir"
  | "screenshots_dir"
  | "documents_dir"
  | "skills_dir"
  | "db_path"
  | "business_db_path"
  | "app_data_dir";

export interface StorageOpenResult {
  target: string;
  path: string;
  message: string;
}

export interface UpdateCheck {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string | null;
  release_name: string | null;
  release_notes: string;
  published_at: string | null;
  asset_name: string | null;
  asset_size: number;
  has_checksum: boolean;
  asset_url: string | null;
  checksum_url: string | null;
  install_supported: boolean;
  checked_at: string;
  error: string | null;
}

export interface UpdateInstallResult {
  status: "started" | string;
  version: string;
  sha256: string;
  message: string;
}
