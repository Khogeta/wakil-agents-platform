export type RouteName = "chat" | "agents" | "history" | "tools" | "skills" | "providers";

export interface RouteState {
  name: RouteName;
  runId: number | null;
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
  max_output_tokens: number;
  memory_enabled: boolean;
  memory_window: number;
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
  max_output_tokens: number;
  memory_enabled: boolean;
  memory_window: number;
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

export interface TraceStep {
  index?: number;
  type: "llm" | "tool" | "final" | "error" | string;
  title: string;
  detail: string;
  status: "success" | "error" | "info" | string;
  duration_ms: number;
  tool?: string;
  input?: Record<string, unknown>;
  output_preview?: string;
  meta?: Record<string, unknown>;
}

export interface Run {
  id: number;
  agent_id: string;
  agent_name: string;
  task: string;
  status: "completed" | "failed" | string;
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
  created_at: string;
}

export interface RunList {
  items: Run[];
  total: number;
  limit: number;
  offset: number;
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
