import type {
  Agent,
  AgentPayload,
  AttachmentInfo,
  DocumentInfo,
  DocumentSearchResponse,
  EvaluationRun,
  EvaluationSet,
  EvaluationSetPayload,
  Health,
  HistoryList,
  Integration,
  IntegrationPayload,
  IntegrationTestResult,
  IntegrationUpdatePayload,
  LangfuseExportResult,
  LangfuseSettings,
  LangfuseSettingsPayload,
  LangfuseTestResult,
  MetricsSnapshot,
  MonitoringOverview,
  OAuthStartResult,
  OAuthStatus,
  Provider,
  ProviderSettingsPayload,
  ProviderTestResult,
  Run,
  RunList,
  SkillCatalog,
  Stats,
  StorageInfo,
  StorageOpenResult,
  StorageOpenTarget,
  StorageSettingsPayload,
  ToolInfo,
  UpdateCheck,
  UpdateInstallResult,
  Workflow,
  WorkflowPayload,
  WorkflowRun,
} from "../types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers: isFormData
        ? { ...(options.headers ?? {}) }
        : {
            "Content-Type": "application/json",
            ...(options.headers ?? {}),
          },
    });
  } catch {
    throw new ApiError("تعذّر الاتصال بخادم منصة «وكيل». تأكد من تشغيل الخادم الخلفي ثم أعد المحاولة.");
  }

  let payload: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    payload = await response.json().catch(() => null);
  }

  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? String((payload as { detail: unknown }).detail)
        : "";
    throw new ApiError(detail || `فشل الطلب (رمز الخطأ ${response.status}). حاول مرة أخرى.`, response.status);
  }
  return payload as T;
}

export const api = {
  health: () => request<Health>("/health"),
  storage: () => request<StorageInfo>("/storage"),
  saveStorageSettings: (payload: StorageSettingsPayload) =>
    request<StorageInfo>("/storage", { method: "PUT", body: JSON.stringify(payload) }),
  resetStorageSettings: () => request<StorageInfo>("/storage", { method: "DELETE" }),
  openStorageLocation: (target: StorageOpenTarget) =>
    request<StorageOpenResult>("/storage/open", {
      method: "POST",
      body: JSON.stringify({ target }),
    }),
  checkUpdates: (force = false) =>
    request<UpdateCheck>(`/updates/check${force ? "?force=true" : ""}`),
  installUpdate: () => request<UpdateInstallResult>("/updates/install", { method: "POST" }),
  agents: () => request<Agent[]>("/agents"),
  createAgent: (payload: AgentPayload) =>
    request<Agent>("/agents", { method: "POST", body: JSON.stringify(payload) }),
  updateAgent: (id: string, payload: Partial<AgentPayload>) =>
    request<Agent>(`/agents/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAgent: (id: string) => request<{ message: string }>(`/agents/${id}`, { method: "DELETE" }),
  providers: () => request<Provider[]>("/providers"),
  saveProvider: (id: string, payload: ProviderSettingsPayload) =>
    request<Provider>(`/providers/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteProvider: (id: string) =>
    request<Provider>(`/providers/${id}`, { method: "DELETE" }),
  testProvider: (id: string) =>
    request<ProviderTestResult>(`/providers/${id}/test`, { method: "POST" }),
  tools: () => request<ToolInfo[]>("/tools"),
  integrations: () => request<Integration[]>("/integrations"),
  createIntegration: (payload: IntegrationPayload) =>
    request<Integration>("/integrations", { method: "POST", body: JSON.stringify(payload) }),
  updateIntegration: (id: string, payload: IntegrationUpdatePayload) =>
    request<Integration>(`/integrations/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteIntegration: (id: string) =>
    request<{ message: string }>(`/integrations/${id}`, { method: "DELETE" }),
  testIntegration: (id: string) =>
    request<IntegrationTestResult>(`/integrations/${id}/test`, { method: "POST" }),
  startOAuth: (
    id: string,
    options: { open_browser?: boolean; return_origin?: string } = {},
  ) =>
    request<OAuthStartResult>(`/integrations/${id}/oauth/start`, {
      method: "POST",
      body: JSON.stringify({
        open_browser: options.open_browser ?? true,
        return_origin: options.return_origin ?? window.location.origin,
      }),
    }),
  oauthStatus: (id: string, state?: string) => {
    const query = state ? `?state=${encodeURIComponent(state)}` : "";
    return request<OAuthStatus>(`/integrations/${id}/oauth/status${query}`);
  },
  cancelOAuth: (id: string) =>
    request<OAuthStatus>(`/integrations/${id}/oauth/cancel`, { method: "POST" }),
  disconnectOAuth: (id: string) =>
    request<Integration>(`/integrations/${id}/oauth/disconnect`, { method: "POST" }),
  skills: () => request<SkillCatalog>("/skills"),
  reloadSkills: () => request<SkillCatalog>("/skills/reload", { method: "POST" }),
  uploadAttachment: (file: File) => {
    const data = new FormData();
    data.append("file", file);
    return request<AttachmentInfo>("/attachments", { method: "POST", body: data });
  },
  deleteAttachment: (id: string) =>
    request<{ message: string }>(`/attachments/${encodeURIComponent(id)}`, { method: "DELETE" }),
  attachmentImageUrl: (id: string) => `/api/attachments/${encodeURIComponent(id)}/image`,
  documents: () => request<DocumentInfo[]>("/documents"),
  uploadDocument: (file: File, title?: string) => {
    const data = new FormData();
    data.append("file", file);
    if (title?.trim()) data.append("title", title.trim());
    return request<DocumentInfo>("/documents", { method: "POST", body: data });
  },
  deleteDocument: (id: string) =>
    request<{ message: string }>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  searchDocuments: (query: string, topK = 4) =>
    request<DocumentSearchResponse>("/documents/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK }),
    }),
  stats: () => request<Stats>("/stats"),
  runs: (params: { agentId?: string; status?: string; limit?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.agentId) query.set("agent_id", params.agentId);
    if (params.status) query.set("status", params.status);
    query.set("limit", String(params.limit ?? 100));
    return request<RunList>(`/runs?${query.toString()}`);
  },
  run: (id: number) => request<Run>(`/runs/${id}`),
  history: (params: { agentId?: string; status?: string; search?: string; limit?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.agentId) query.set("agent_id", params.agentId);
    if (params.status) query.set("status", params.status);
    if (params.search?.trim()) query.set("search", params.search.trim());
    query.set("limit", String(params.limit ?? 100));
    return request<HistoryList>(`/history?${query.toString()}`);
  },
  runOrchestration: (
    supervisorId: string,
    memberIds: string[],
    task: string,
    attachmentIds: string[] = [],
  ) =>
    request<WorkflowRun>("/orchestrations", {
      method: "POST",
      body: JSON.stringify({
        supervisor_id: supervisorId,
        member_ids: memberIds,
        task,
        ...(attachmentIds.length ? { attachment_ids: attachmentIds } : {}),
      }),
    }),
  createRun: (agentId: string, task: string, attachmentIds: string[] = []) =>
    request<Run>("/runs", {
      method: "POST",
      body: JSON.stringify({
        agent_id: agentId,
        task,
        ...(attachmentIds.length ? { attachment_ids: attachmentIds } : {}),
      }),
    }),
  approveRun: (runId: number, decision: "approve" | "reject", note?: string) =>
    request<Run>(`/runs/${runId}/approval`, {
      method: "POST",
      body: JSON.stringify({ decision, ...(note && note.trim() ? { note: note.trim() } : {}) }),
    }),
  putRunFeedback: (runId: number, rating: 1 | -1, note = "") =>
    request<Run>(`/runs/${runId}/feedback`, {
      method: "PUT",
      body: JSON.stringify({ rating, ...(note.trim() ? { note: note.trim() } : {}) }),
    }),
  clearRunFeedback: (runId: number) =>
    request<Run>(`/runs/${runId}/feedback`, { method: "DELETE" }),
  monitoringOverview: (days = 14, snapshotsLimit = 12) =>
    request<MonitoringOverview>(
      `/monitoring/overview?days=${encodeURIComponent(String(days))}&snapshots_limit=${encodeURIComponent(String(snapshotsLimit))}`,
    ),
  monitoringSnapshots: (limit = 30) =>
    request<MetricsSnapshot[]>(`/monitoring/snapshots?limit=${encodeURIComponent(String(limit))}`),
  createMonitoringSnapshot: (windowHours = 24) =>
    request<MetricsSnapshot>(
      `/monitoring/snapshots?window_hours=${encodeURIComponent(String(windowHours))}`,
      { method: "POST" },
    ),
  langfuseSettings: () => request<LangfuseSettings>("/monitoring/langfuse"),
  saveLangfuseSettings: (payload: LangfuseSettingsPayload) =>
    request<LangfuseSettings>("/monitoring/langfuse", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteLangfuseSettings: () =>
    request<LangfuseSettings>("/monitoring/langfuse", { method: "DELETE" }),
  testLangfuse: () =>
    request<LangfuseTestResult>("/monitoring/langfuse/test", { method: "POST" }),
  exportLangfuse: (limit = 50) =>
    request<LangfuseExportResult>(
      `/monitoring/langfuse/export?limit=${encodeURIComponent(String(limit))}`,
      { method: "POST" },
    ),
  workflows: () => request<Workflow[]>("/workflows"),
  createWorkflow: (payload: WorkflowPayload) =>
    request<Workflow>("/workflows", { method: "POST", body: JSON.stringify(payload) }),
  updateWorkflow: (id: string, payload: Partial<WorkflowPayload>) =>
    request<Workflow>(`/workflows/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteWorkflow: (id: string) =>
    request<{ message: string }>(`/workflows/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  runWorkflow: (id: string, task: string) =>
    request<WorkflowRun>(`/workflows/${encodeURIComponent(id)}/runs`, {
      method: "POST",
      body: JSON.stringify({ task }),
    }),
  workflowRuns: (workflowId?: string, limit = 30) => {
    const query = new URLSearchParams();
    if (workflowId) query.set("workflow_id", workflowId);
    query.set("limit", String(limit));
    return request<WorkflowRun[]>(`/workflow-runs?${query.toString()}`);
  },
  workflowRun: (id: number) =>
    request<WorkflowRun>(`/workflow-runs/${encodeURIComponent(String(id))}`),
  resumeWorkflowRun: (id: number) =>
    request<WorkflowRun>(`/workflow-runs/${encodeURIComponent(String(id))}/resume`, {
      method: "POST",
    }),
  decideWorkflowApproval: (id: number, decision: "approve" | "reject", note?: string) =>
    request<WorkflowRun>(`/workflow-runs/${encodeURIComponent(String(id))}/approval`, {
      method: "POST",
      body: JSON.stringify({ decision, ...(note && note.trim() ? { note: note.trim() } : {}) }),
    }),
  evaluationSets: () => request<EvaluationSet[]>("/evaluation-sets"),
  createEvaluationSet: (payload: EvaluationSetPayload) =>
    request<EvaluationSet>("/evaluation-sets", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateEvaluationSet: (id: string, payload: Partial<EvaluationSetPayload>) =>
    request<EvaluationSet>(`/evaluation-sets/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteEvaluationSet: (id: string) =>
    request<{ message: string }>(`/evaluation-sets/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  evaluationRuns: (setId: string, limit = 20) =>
    request<EvaluationRun[]>(
      `/evaluation-sets/${encodeURIComponent(setId)}/runs?limit=${encodeURIComponent(String(limit))}`,
    ),
  runEvaluation: (setId: string) =>
    request<EvaluationRun>(`/evaluation-sets/${encodeURIComponent(setId)}/runs`, {
      method: "POST",
    }),
  setEvaluationBaseline: (setId: string, runId: number) =>
    request<EvaluationSet>(
      `/evaluation-sets/${encodeURIComponent(setId)}/runs/${encodeURIComponent(String(runId))}/baseline`,
      { method: "POST" },
    ),
};
