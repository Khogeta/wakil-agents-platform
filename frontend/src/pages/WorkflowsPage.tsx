import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Circle,
  Clock,
  Coins,
  Crown,
  FlaskConical,
  Hash,
  ListChecks,
  Loader2,
  Minus,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Target,
  Trash2,
  TrendingDown,
  TrendingUp,
  Users,
  Workflow as WorkflowIcon,
  X,
  XCircle,
} from "lucide-react";
import type {
  Agent,
  EvaluationRegression,
  EvaluationRun,
  EvaluationSet,
  RegressionMarker,
  Workflow,
  WorkflowRun,
  WorkflowStepStatus,
} from "../types";
import { api, ApiError } from "../lib/api";
import {
  formatCost,
  formatDateTime,
  formatDuration,
  formatNumber,
  relativeTime,
  statusLabel,
  truncate,
} from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";
import { ApprovalCard } from "../components/ApprovalCard";
import { EvaluationSetFormModal } from "../components/EvaluationSetFormModal";
import { MarkdownContent } from "../components/MarkdownContent";
import { WorkflowFormModal } from "../components/WorkflowFormModal";

interface WorkflowsPageProps {
  agents: Agent[];
  onRefresh: () => Promise<void>;
  onOpenRun: (runId: number) => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

type TabName = "flows" | "evals";

const WORKFLOW_STATUS_LABELS: Record<string, string> = {
  running: "قيد التشغيل",
  completed: "مكتمل",
  failed: "فشل",
  awaiting_approval: "بانتظار الموافقة",
};

const STEP_STATUS_LABELS: Record<WorkflowStepStatus, string> = {
  pending: "بانتظار الدور",
  awaiting_approval: "بانتظار الموافقة",
  completed: "مكتملة",
  failed: "فشلت",
};

const REGRESSION_LABELS: Record<RegressionMarker, string> = {
  baseline: "خط الأساس",
  regression: "انحدار",
  improvement: "تحسّن",
  unchanged: "ثابت",
  new: "حالة جديدة",
};

const FLOW_SUGGESTIONS = [
  "أعد تقريراً يجمع بين سياسة الإجازات السنوية وأداء المبيعات الشهرية مع أبرز المخاطر والتوصيات.",
  "لخّص سياسة الإجازات السنوية وحدّد الحد الأقصى لأيام الترحيل.",
  "ما قيمة خصم 15% على مبلغ 2400 ريال؟",
];

function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)}%`;
}

function formatDelta(value: number): string {
  const abs = Number.isInteger(value) ? Math.abs(value).toFixed(0) : Math.abs(value).toFixed(1);
  if (value > 0) return `+${abs}%`;
  if (value < 0) return `-${abs}%`;
  return "0%";
}

function WorkflowStatusPill({ status }: { status: string }) {
  const label = WORKFLOW_STATUS_LABELS[status] ?? statusLabel(status);
  return (
    <span className={`wf-status wf-status-${status}`}>
      {status === "completed" && <CheckCircle2 size={14} />}
      {status === "failed" && <XCircle size={14} />}
      {status === "awaiting_approval" && <Clock size={14} />}
      {status === "running" && <Loader2 size={14} className="spin" />}
      {label}
    </span>
  );
}

function StepStatusIcon({ status }: { status: WorkflowStepStatus }) {
  if (status === "completed") return <CheckCircle2 size={18} />;
  if (status === "failed") return <XCircle size={18} />;
  if (status === "awaiting_approval") return <Clock size={18} />;
  return <Circle size={17} />;
}

function RegressionBadge({ marker }: { marker: RegressionMarker }) {
  return (
    <span className={`eval-marker marker-${marker}`}>
      {marker === "baseline" && <ShieldCheck size={12} />}
      {marker === "regression" && <TrendingDown size={12} />}
      {marker === "improvement" && <TrendingUp size={12} />}
      {marker === "unchanged" && <Minus size={12} />}
      {marker === "new" && <Plus size={12} />}
      {REGRESSION_LABELS[marker]}
    </span>
  );
}

function RegressionSummary({ regression }: { regression: EvaluationRegression }) {
  if (!regression.has_baseline) return null;
  const deltaTone =
    regression.pass_rate_delta < 0
      ? "is-negative"
      : regression.pass_rate_delta > 0
        ? "is-positive"
        : "";
  const scoreTone =
    regression.avg_score_delta < 0
      ? "is-negative"
      : regression.avg_score_delta > 0
        ? "is-positive"
        : "";
  return (
    <div className="eval-regression-strip">
      <span className="eval-regression-ref">
        مقارنة بخط الأساس #{regression.baseline_run_id}
      </span>
      <span className={deltaTone}>فارق النجاح {formatDelta(regression.pass_rate_delta)}</span>
      <span className={scoreTone}>فارق الدرجة {formatDelta(regression.avg_score_delta)}</span>
      {regression.regressions > 0 && (
        <span className="is-negative">
          <TrendingDown size={12} /> {formatNumber(regression.regressions)} انحدار
        </span>
      )}
      {regression.improvements > 0 && (
        <span className="is-positive">
          <TrendingUp size={12} /> {formatNumber(regression.improvements)} تحسّن
        </span>
      )}
      {regression.unchanged > 0 && (
        <span>
          <Minus size={12} /> {formatNumber(regression.unchanged)} ثابت
        </span>
      )}
      {regression.new_cases > 0 && (
        <span>
          <Plus size={12} /> {formatNumber(regression.new_cases)} حالة جديدة
        </span>
      )}
    </div>
  );
}

export function WorkflowsPage({
  agents,
  onRefresh,
  onOpenRun,
  notify,
}: WorkflowsPageProps) {
  const [tab, setTab] = useState<TabName>("flows");
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [evalSets, setEvalSets] = useState<EvaluationSet[]>([]);
  const [selectedSetId, setSelectedSetId] = useState("");
  const [evalRuns, setEvalRuns] = useState<EvaluationRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [evalLoading, setEvalLoading] = useState(false);

  const [composerWorkflowId, setComposerWorkflowId] = useState("");
  const [task, setTask] = useState("");
  const [runBusy, setRunBusy] = useState(false);
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);
  const [action, setAction] = useState<{ runId: number; kind: "resume" | "approve" | "reject" } | null>(
    null,
  );
  const [approvalError, setApprovalError] = useState<{ runId: number; message: string } | null>(null);

  const [workflowModalOpen, setWorkflowModalOpen] = useState(false);
  const [editingWorkflow, setEditingWorkflow] = useState<Workflow | null>(null);
  const [workflowDeleteTarget, setWorkflowDeleteTarget] = useState<Workflow | null>(null);
  const [workflowDeleting, setWorkflowDeleting] = useState(false);
  const [workflowDeleteError, setWorkflowDeleteError] = useState("");

  const [evalModalOpen, setEvalModalOpen] = useState(false);
  const [editingEvalSet, setEditingEvalSet] = useState<EvaluationSet | null>(null);
  const [evalDeleteTarget, setEvalDeleteTarget] = useState<EvaluationSet | null>(null);
  const [evalDeleting, setEvalDeleting] = useState(false);
  const [evalDeleteError, setEvalDeleteError] = useState("");
  const [evalBusyId, setEvalBusyId] = useState<string | null>(null);
  const [baselineBusy, setBaselineBusy] = useState<{ setId: string; runId: number } | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [workflowData, runData, setData] = await Promise.all([
        api.workflows(),
        api.workflowRuns(undefined, 20),
        api.evaluationSets(),
      ]);
      setWorkflows(workflowData);
      setRuns(runData);
      setEvalSets(setData);
      setComposerWorkflowId((previous) =>
        workflowData.some((item) => item.id === previous) ? previous : workflowData[0]?.id ?? "",
      );
      setSelectedSetId((previous) =>
        setData.some((item) => item.id === previous) ? previous : setData[0]?.id ?? "",
      );
      setError("");
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : "تعذّر تحميل التدفقات ومجموعات التقييم. تأكد من تشغيل الخادم ثم حاول مرة أخرى.";
      setError(message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const loadEvalRuns = useCallback(async (setId: string) => {
    if (!setId) {
      setEvalRuns([]);
      return;
    }
    setEvalLoading(true);
    try {
      setEvalRuns(await api.evaluationRuns(setId, 20));
    } catch (err) {
      setEvalRuns([]);
      notify(
        err instanceof ApiError ? err.message : "تعذّر تحميل سجل التقييم. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setEvalLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    void loadEvalRuns(selectedSetId);
  }, [selectedSetId, loadEvalRuns]);

  const refreshWorkflows = useCallback(async () => {
    try {
      const list = await api.workflows();
      setWorkflows(list);
      setComposerWorkflowId((previous) =>
        list.some((item) => item.id === previous) ? previous : list[0]?.id ?? "",
      );
    } catch {
      // نُبقي القائمة المعروضة إن فشل تحديث البطاقات فقط.
    }
  }, []);

  const refreshAll = async () => {
    setRefreshing(true);
    try {
      setLoading(false);
      await loadAll();
      if (selectedSetId) await loadEvalRuns(selectedSetId);
    } finally {
      setRefreshing(false);
    }
  };

  const replaceRun = (updated: WorkflowRun) => {
    setRuns((previous) => {
      const exists = previous.some((item) => item.id === updated.id);
      const next = exists
        ? previous.map((item) => (item.id === updated.id ? updated : item))
        : [updated, ...previous];
      return next.slice(0, 20);
    });
  };

  const composerWorkflow = workflows.find((item) => item.id === composerWorkflowId) ?? null;

  const submitWorkflowRun = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (runBusy) return;
    if (!composerWorkflowId) {
      notify("أنشئ تدفقاً أولاً ثم اختره لتشغيل مهمة.", "error");
      return;
    }
    const cleanTask = task.trim();
    if (!cleanTask) {
      notify("اكتب المهمة المطلوب تنفيذها عبر التدفق.", "error");
      return;
    }
    setRunBusy(true);
    try {
      const result = await api.runWorkflow(composerWorkflowId, cleanTask);
      replaceRun(result);
      setExpandedRunId(result.id);
      setTask("");
      if (result.status === "completed") {
        notify("اكتمل التدفق متعدد الوكلاء ونسّق المشرف الإجابة النهائية.", "success");
      } else if (result.status === "awaiting_approval") {
        notify("توقف التدفق عند مهمة فرعية بانتظار موافقتك. نقطة الحفظ محفوظة.", "info");
      } else {
        notify(
          result.error
            ? `تعذّر إكمال التدفق: ${result.error}`
            : "تعذّر إكمال التدفق. حُفظت نقطة الاستئناف ويمكنك المحاولة من جديد.",
          "error",
        );
      }
      await Promise.allSettled([refreshWorkflows(), onRefresh()]);
      window.setTimeout(() => {
        document
          .getElementById(`workflow-run-${result.id}`)
          ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }, 100);
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر تشغيل التدفق. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setRunBusy(false);
    }
  };

  const resumeRun = async (runId: number) => {
    if (action) return;
    setAction({ runId, kind: "resume" });
    setApprovalError(null);
    try {
      const result = await api.resumeWorkflowRun(runId);
      replaceRun(result);
      setExpandedRunId(result.id);
      if (result.status === "completed") {
        notify("استُئنف التدفق من نقطة الحفظ واكتمل بنجاح.", "success");
      } else if (result.status === "awaiting_approval") {
        notify("التدفق لا يزال بانتظار موافقة بشرية على مهمة فرعية.", "info");
      } else {
        notify(
          result.error
            ? `تعذّر إكمال التدفق: ${result.error}`
            : "لم يكتمل التدفق بعد. نقطة الحفظ محفوظة للمحاولة القادمة.",
          "error",
        );
      }
      await Promise.allSettled([refreshWorkflows(), onRefresh()]);
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر استئناف التدفق. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setAction(null);
    }
  };

  const decideApproval = async (runId: number, decision: "approve" | "reject", note: string) => {
    if (action) return;
    setAction({ runId, kind: decision });
    setApprovalError(null);
    try {
      const result = await api.decideWorkflowApproval(runId, decision, note);
      replaceRun(result);
      setExpandedRunId(result.id);
      if (result.status === "completed") {
        notify(
          decision === "approve"
            ? "تمت الموافقة واكتمل التدفق بنجاح."
            : "تم رفض العملية واكتمل التدفق مع تسجيل القرار.",
          "success",
        );
      } else if (result.status === "awaiting_approval") {
        notify("لا يزال التدفق بانتظار موافقة إضافية على مهمة فرعية.", "info");
      } else {
        notify(
          result.error
            ? `تعذّر إكمال التدفق: ${result.error}`
            : "لم يكتمل التدفق بعد. نقطة الحفظ محفوظة.",
          "error",
        );
      }
      await Promise.allSettled([refreshWorkflows(), onRefresh()]);
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر حفظ قرار الموافقة. حاول مرة أخرى.";
      setApprovalError({ runId, message });
      notify(message, "error");
    } finally {
      setAction(null);
    }
  };

  const handleWorkflowSaved = async (saved: Workflow, mode: "create" | "edit") => {
    setWorkflowModalOpen(false);
    setEditingWorkflow(null);
    await refreshWorkflows();
    if (mode === "create") {
      setComposerWorkflowId(saved.id);
      setTab("flows");
    }
    notify(
      mode === "create"
        ? `تم إنشاء التدفق «${saved.name}» وأصبح جاهزاً للتشغيل.`
        : `تم حفظ تعديلات التدفق «${saved.name}».`,
      "success",
    );
  };

  const confirmDeleteWorkflow = async () => {
    if (!workflowDeleteTarget || workflowDeleting) return;
    setWorkflowDeleting(true);
    setWorkflowDeleteError("");
    try {
      const name = workflowDeleteTarget.name;
      const result = await api.deleteWorkflow(workflowDeleteTarget.id);
      setWorkflowDeleteTarget(null);
      await refreshWorkflows();
      notify(result.message || `تم حذف التدفق «${name}».`, "info");
    } catch (err) {
      setWorkflowDeleteError(
        err instanceof ApiError ? err.message : "تعذّر حذف التدفق. حاول مرة أخرى.",
      );
    } finally {
      setWorkflowDeleting(false);
    }
  };

  const handleEvalSaved = async (saved: EvaluationSet, mode: "create" | "edit") => {
    setEvalModalOpen(false);
    setEditingEvalSet(null);
    try {
      const list = await api.evaluationSets();
      setEvalSets(list);
      setSelectedSetId(saved.id);
      await loadEvalRuns(saved.id);
    } catch {
      await loadAll();
    }
    notify(
      mode === "create"
        ? `تم إنشاء مجموعة التقييم «${saved.name}». شغّلها لتحديد خط الأساس.`
        : `تم حفظ تعديلات مجموعة التقييم «${saved.name}».`,
      "success",
    );
  };

  const confirmDeleteEval = async () => {
    if (!evalDeleteTarget || evalDeleting) return;
    setEvalDeleting(true);
    setEvalDeleteError("");
    try {
      const name = evalDeleteTarget.name;
      await api.deleteEvaluationSet(evalDeleteTarget.id);
      setEvalDeleteTarget(null);
      const list = await api.evaluationSets();
      setEvalSets(list);
      const nextId = selectedSetId === evalDeleteTarget.id ? list[0]?.id ?? "" : selectedSetId;
      setSelectedSetId(nextId);
      if (nextId) await loadEvalRuns(nextId);
      else setEvalRuns([]);
      notify(`تم حذف مجموعة التقييم «${name}» وسجل تشغيلاتها.`, "info");
    } catch (err) {
      setEvalDeleteError(
        err instanceof ApiError ? err.message : "تعذّر حذف مجموعة التقييم. حاول مرة أخرى.",
      );
    } finally {
      setEvalDeleting(false);
    }
  };

  const runEvaluation = async (setId: string) => {
    if (evalBusyId) return;
    setEvalBusyId(setId);
    try {
      const result = await api.runEvaluation(setId);
      setEvalRuns((previous) =>
        [result, ...previous.filter((item) => item.id !== result.id)].slice(0, 20),
      );
      try {
        const list = await api.evaluationSets();
        setEvalSets(list);
      } catch {
        // يبقى سجل التشغيل الجديد معروضاً حتى لو تعذّر تحديث بطاقات الملخص.
      }
      if (result.regression.has_baseline && result.regression.regressions > 0) {
        notify(
          `اكتمل التقييم: رُصد ${formatNumber(result.regression.regressions)} انحدار مقارنة بخط الأساس.`,
          "info",
        );
      } else if (result.passed_count === result.total_count) {
        notify(
          `اكتمل التقييم: نجحت جميع الحالات (${formatNumber(result.total_count)}/${formatNumber(
            result.total_count,
          )}).`,
          "success",
        );
      } else {
        notify(
          `اكتمل التقييم: نجحت ${formatNumber(result.passed_count)} من ${formatNumber(
            result.total_count,
          )} حالة.`,
          "info",
        );
      }
      await onRefresh();
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر تشغيل التقييم. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setEvalBusyId(null);
    }
  };

  const setBaseline = async (setId: string, runId: number) => {
    if (baselineBusy) return;
    setBaselineBusy({ setId, runId });
    try {
      const updated = await api.setEvaluationBaseline(setId, runId);
      setEvalSets((previous) =>
        previous.map((item) => (item.id === updated.id ? updated : item)),
      );
      await loadEvalRuns(setId);
      notify("تم تعيين خط الأساس الجديد للمقارنات القادمة.", "success");
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر تعيين خط الأساس. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setBaselineBusy(null);
    }
  };

  const openWorkflowRun = async (runId: number) => {
    try {
      const run = await api.workflowRun(runId);
      setRuns((previous) => {
        const exists = previous.some((item) => item.id === run.id);
        const next = exists
          ? previous.map((item) => (item.id === run.id ? run : item))
          : [run, ...previous];
        return next.slice(0, 20);
      });
      setTab("flows");
      setExpandedRunId(runId);
      window.setTimeout(() => {
        document
          .getElementById(`workflow-run-${runId}`)
          ?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 120);
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر فتح تشغيل التدفق المطلوب.",
        "error",
      );
    }
  };

  const selectedEvalSet = evalSets.find((item) => item.id === selectedSetId) ?? null;
  const latestEvalRun =
    evalRuns.find((item) => item.id === selectedEvalSet?.latest_run_id) ?? evalRuns[0] ?? null;

  const renderWorkflowRun = (run: WorkflowRun) => {
    const isBusy = action?.runId === run.id;
    const progress =
      run.total_steps > 0
        ? Math.round((run.completed_steps / run.total_steps) * 100)
        : run.status === "completed"
          ? 100
          : 0;
    return (
      <article
        key={run.id}
        id={`workflow-run-${run.id}`}
        className={`workflow-run-card wf-run-${run.status}`}
      >
        <div className="workflow-run-head">
          <div className="workflow-run-title">
            <span className="run-id-chip">
              <Hash size={12} /> تشغيل {run.id}
            </span>
            <h3>{run.workflow_name}</h3>
            <p>{run.task}</p>
          </div>
          <WorkflowStatusPill status={run.status} />
        </div>

        <div className="workflow-run-meta">
          <span>
            <Crown size={13} /> المشرف: {run.supervisor_name}
          </span>
          <span title={formatDateTime(run.created_at)}>
            <Clock size={13} /> {relativeTime(run.created_at)} · {formatDateTime(run.created_at)}
          </span>
          <span>
            <ListChecks size={13} /> {formatNumber(run.completed_steps)}/
            {formatNumber(run.total_steps)} مهام مكتملة
          </span>
          <span>
            <Hash size={13} /> {formatNumber(run.input_tokens + run.output_tokens)} رمز
          </span>
          <span>
            <Coins size={13} /> {formatCost(run.cost_usd)}
          </span>
          <span>
            <Activity size={13} /> {formatDuration(run.duration_ms)}
          </span>
        </div>

        {run.total_steps > 0 && (
          <div className="workflow-progress-row" aria-label="تقدم التدفق">
            <div className="workflow-progress">
              <span style={{ width: `${progress}%` }} />
            </div>
            <span>{progress}%</span>
          </div>
        )}

        {run.plan.length > 0 && (
          <ol className="workflow-plan-list">
            {run.plan.map((step) => {
              const agent = agents.find((item) => item.id === step.agent_id);
              return (
                <li key={`${run.id}-${step.index}`} className={`workflow-plan-step step-${step.status}`}>
                  <span className="plan-step-status" aria-hidden="true">
                    <StepStatusIcon status={step.status} />
                  </span>
                  <div className="plan-step-body">
                    <div className="plan-step-head">
                      <div className="plan-step-agent-title">
                        <AgentAvatar
                          icon={agent?.icon ?? "bot"}
                          color={agent?.color ?? "teal"}
                          size={30}
                        />
                        <div>
                          <strong>{step.title}</strong>
                          <small>
                            {step.agent_name} · {STEP_STATUS_LABELS[step.status]}
                          </small>
                        </div>
                      </div>
                      {step.run_id && (
                        <button
                          type="button"
                          className="ghost-mini-btn"
                          onClick={() => onOpenRun(step.run_id as number)}
                        >
                          <ListChecks size={13} /> عرض الأثر
                        </button>
                      )}
                    </div>
                    {step.rationale && <p className="plan-step-rationale">{step.rationale}</p>}
                    <details className="plan-step-details">
                      <summary>المهمة الفرعية</summary>
                      <pre className="plan-step-subtask" dir="auto">
                        {step.subtask}
                      </pre>
                    </details>
                    {step.error && (
                      <p className="plan-step-error" role="alert">
                        <AlertTriangle size={13} /> {step.error}
                      </p>
                    )}
                    {step.output && (
                      <details className="plan-step-output">
                        <summary>
                          نتيجة الوكيل ({formatNumber(step.output.length)} حرفاً)
                        </summary>
                        <div className="workflow-markdown">
                          <MarkdownContent content={step.output} />
                        </div>
                      </details>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        )}

        {run.status === "awaiting_approval" && run.pending_approval && (
          <div className="workflow-approval-wrap">
            <div className="workflow-checkpoint-banner">
              <ShieldCheck size={15} />
              <span>
                نقطة الحفظ محفوظة. بعد قرارك يكمل التدفق من هذه المهمة دون إعادة المهام المكتملة.
              </span>
            </div>
            <ApprovalCard
              key={`${run.id}-${run.pending_run_id}`}
              approval={run.pending_approval}
              busy={isBusy && (action?.kind === "approve" || action?.kind === "reject")}
              error={approvalError?.runId === run.id ? approvalError.message : ""}
              onApprove={(note) => decideApproval(run.id, "approve", note)}
              onReject={(note) => decideApproval(run.id, "reject", note)}
            />
          </div>
        )}

        {run.status === "awaiting_approval" && !run.pending_approval && (
          <div className="workflow-checkpoint-box">
            <div className="workflow-checkpoint-text">
              <ShieldCheck size={18} />
              <div>
                <strong>هل تم اتخاذ قرار الموافقة من مكان آخر؟</strong>
                <p>
                  يمكنك متابعة التدفق من نقطة الحفظ الحالية ليلتقط آخر حالة للمهمة الفرعية وينهي
                  التجميع.
                </p>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void resumeRun(run.id)}
              disabled={isBusy}
            >
              {isBusy && action?.kind === "resume" ? (
                <Loader2 size={15} className="spin" />
              ) : (
                <RotateCcw size={15} />
              )}
              متابعة التدفق
            </button>
          </div>
        )}

        {(run.status === "failed" || run.status === "running") && (
          <div className="workflow-checkpoint-box">
            <div className="workflow-checkpoint-text">
              <RotateCcw size={18} />
              <div>
                <strong>نقطة الاستئناف محفوظة</strong>
                <p>
                  {run.status === "failed"
                    ? "يمكنك استئناف التدفق من المهمة المتوقفة دون إعادة المهام المكتملة."
                    : "إذا انقطع التنفيذ يمكنك متابعة التدفق من آخر نقطة حفظ."}
                </p>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void resumeRun(run.id)}
              disabled={isBusy}
            >
              {isBusy && action?.kind === "resume" ? (
                <Loader2 size={15} className="spin" />
              ) : (
                <RotateCcw size={15} />
              )}
              استئناف من نقطة الحفظ
            </button>
          </div>
        )}

        {run.error && (
          <p className="workflow-run-error" role="alert">
            <AlertTriangle size={15} />
            <span>{run.error}</span>
          </p>
        )}

        {run.final_output && (
          <details className="workflow-final-output" open={run.id === expandedRunId}>
            <summary>
              <span>
                <Sparkles size={15} /> الإجابة النهائية المنسّقة
              </span>
              <small>{formatNumber(run.final_output.length)} حرفاً</small>
            </summary>
            <div className="workflow-markdown">
              <MarkdownContent content={run.final_output} />
            </div>
          </details>
        )}
      </article>
    );
  };

  const renderEvaluationRun = (run: EvaluationRun) => {
    const baselineBusyHere =
      baselineBusy?.setId === run.set_id && baselineBusy.runId === run.id;
    return (
      <article
        key={run.id}
        className={`eval-run-card ${run.is_baseline ? "is-baseline" : ""} ${
          run.regression.has_regressions ? "has-regression" : ""
        }`}
      >
        <div className="eval-run-head">
          <div className="eval-run-title">
            <span className="run-id-chip">
              <Hash size={12} /> تشغيل {run.id}
            </span>
            {run.is_baseline && (
              <span className="eval-baseline-badge">
                <ShieldCheck size={12} /> خط الأساس الحالي
              </span>
            )}
            {run.regression.has_baseline && (
              <span
                className={`eval-reg-badge ${
                  run.regression.has_regressions
                    ? "is-regression"
                    : run.regression.improvements > 0
                      ? "is-improvement"
                      : "is-stable"
                }`}
              >
                {run.regression.has_regressions ? (
                  <TrendingDown size={12} />
                ) : run.regression.improvements > 0 ? (
                  <TrendingUp size={12} />
                ) : (
                  <Minus size={12} />
                )}
                {run.regression.has_regressions
                  ? "انحدار"
                  : run.regression.improvements > 0
                    ? "تحسّن"
                    : "مستقر"}
              </span>
            )}
            <span className="eval-run-time">{formatDateTime(run.created_at)}</span>
          </div>
          {!run.is_baseline && (
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => void setBaseline(run.set_id, run.id)}
              disabled={baselineBusy !== null}
            >
              {baselineBusyHere ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <ShieldCheck size={14} />
              )}
              تعيين كخط أساس
            </button>
          )}
        </div>

        <div className="eval-run-metrics">
          <span className="eval-metric-main">
            <strong>{formatPercent(run.pass_rate)}</strong>
            <small>نسبة النجاح</small>
          </span>
          <span>
            <strong>{formatPercent(run.avg_score)}</strong>
            <small>متوسط الدرجة</small>
          </span>
          <span>
            <strong>
              {formatNumber(run.passed_count)}/{formatNumber(run.total_count)}
            </strong>
            <small>حالات ناجحة</small>
          </span>
          <span>
            <strong>{formatNumber(run.total_tokens)}</strong>
            <small>رمز</small>
          </span>
          <span>
            <strong>{formatCost(run.cost_usd)}</strong>
            <small>التكلفة</small>
          </span>
          <span>
            <strong>{formatDuration(run.duration_ms)}</strong>
            <small>المدة</small>
          </span>
        </div>

        <RegressionSummary regression={run.regression} />

        <div className="eval-results-list">
          {run.results.map((result) => (
            <article
              key={`${run.id}-${result.case_id}`}
              className={`eval-result ${result.passed ? "is-passed" : "is-failed"} eval-result-reg-${
                result.regression
              }`}
            >
              <div className="eval-result-head">
                <span className={`eval-result-icon ${result.passed ? "is-passed" : "is-failed"}`}>
                  {result.passed ? <CheckCircle2 size={17} /> : <XCircle size={17} />}
                </span>
                <div className="eval-result-title">
                  <div className="eval-result-tags">
                    <span
                      className={`eval-result-status ${result.passed ? "is-passed" : "is-failed"}`}
                    >
                      {result.passed ? "ناجحة" : "غير ناجحة"}
                    </span>
                    <RegressionBadge marker={result.regression} />
                    <span className="eval-result-score">
                      الدرجة {formatPercent(result.score)}
                    </span>
                    {result.status !== "completed" && (
                      <span className="eval-run-status-warn">{statusLabel(result.status)}</span>
                    )}
                  </div>
                  <p>{result.task}</p>
                </div>
                {result.expected_keywords.length > 0 ? (
                  <div className="eval-result-keywords">
                    {result.matched_keywords.map((keyword) => (
                      <span key={`m-${keyword}`} className="keyword-chip is-matched">
                        <Check size={11} /> {keyword}
                      </span>
                    ))}
                    {result.missing_keywords.map((keyword) => (
                      <span key={`x-${keyword}`} className="keyword-chip is-missing">
                        <X size={11} /> {keyword}
                      </span>
                    ))}
                  </div>
                ) : (
                  <span className="eval-no-keywords">يكفي اكتمال التنفيذ</span>
                )}
              </div>

              {result.error && (
                <p className="eval-result-error" role="alert">
                  <AlertTriangle size={13} /> {result.error}
                </p>
              )}

              <div className="eval-result-foot">
                <div className="eval-result-links">
                  {result.workflow_run_id && (
                    <button
                      type="button"
                      className="ghost-mini-btn"
                      onClick={() => void openWorkflowRun(result.workflow_run_id as number)}
                    >
                      <WorkflowIcon size={13} /> فتح تشغيل التدفق #{result.workflow_run_id}
                    </button>
                  )}
                  {result.agent_run_id && (
                    <button
                      type="button"
                      className="ghost-mini-btn"
                      onClick={() => onOpenRun(result.agent_run_id as number)}
                    >
                      <ListChecks size={13} /> عرض أثر التنفيذ #{result.agent_run_id}
                    </button>
                  )}
                </div>
                <span className="eval-result-meta">
                  {formatDuration(result.duration_ms)} ·{" "}
                  {formatNumber(result.input_tokens + result.output_tokens)} رمز ·{" "}
                  {formatCost(result.cost_usd)}
                </span>
              </div>

              {result.output_excerpt && (
                <details className="eval-output-details">
                  <summary>عرض مخرجات الحالة</summary>
                  <div className="workflow-markdown">
                    <MarkdownContent content={result.output_excerpt} />
                  </div>
                </details>
              )}
            </article>
          ))}
        </div>
      </article>
    );
  };

  const renderFlowsTab = () => (
    <>
      <section className="workflow-composer">
        <div className="workflow-composer-head">
          <span className="workflow-card-icon">
            <Play size={17} />
          </span>
          <div>
            <h2>تشغيل تدفق متعدد الوكلاء</h2>
            <p>
              اختر فريقاً واكتب المهمة؛ يوزّع وكيل المشرف المهام على الأعضاء ثم يجمع نتائجهم في
              إجابة نهائية منسّقة.
            </p>
          </div>
        </div>

        {workflows.length === 0 ? (
          <div className="workflow-inline-empty">
            <p>لا توجد تدفقات جاهزة بعد. أنشئ تدفقاً وحدّد وكيل المشرف وفريق التنفيذ.</p>
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => {
                setEditingWorkflow(null);
                setWorkflowModalOpen(true);
              }}
            >
              <Plus size={15} /> إنشاء أول تدفق
            </button>
          </div>
        ) : (
          <form className="workflow-composer-form" onSubmit={(event) => void submitWorkflowRun(event)}>
            <div className="workflow-composer-top">
              <div className="field workflow-composer-select">
                <label htmlFor="composer-workflow">التدفق</label>
                <select
                  id="composer-workflow"
                  className="select-input"
                  value={composerWorkflowId}
                  onChange={(event) => setComposerWorkflowId(event.target.value)}
                  disabled={runBusy}
                >
                  {workflows.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} — المشرف: {item.supervisor_name}
                    </option>
                  ))}
                </select>
              </div>

              {composerWorkflow && (
                <div className="composer-team">
                  <div className="composer-team-row">
                    <span className="workflow-role-label">
                      <Crown size={12} /> المشرف
                    </span>
                    <span className="composer-person">
                      {composerWorkflow.supervisor && (
                        <AgentAvatar
                          icon={composerWorkflow.supervisor.icon}
                          color={composerWorkflow.supervisor.color}
                          size={24}
                        />
                      )}
                      {composerWorkflow.supervisor_name}
                    </span>
                  </div>
                  <div className="composer-team-row">
                    <span className="workflow-role-label">
                      <Users size={12} /> الفريق
                    </span>
                    <span className="composer-members">
                      {composerWorkflow.members.map((member) => (
                        <span key={member.id} className="composer-person">
                          <AgentAvatar icon={member.icon} color={member.color} size={24} />
                          {member.name}
                        </span>
                      ))}
                    </span>
                  </div>
                </div>
              )}
            </div>

            <div className="field">
              <label htmlFor="composer-task">المهمة المطلوبة من الفريق</label>
              <textarea
                id="composer-task"
                className="text-area workflow-task-input"
                value={task}
                onChange={(event) => setTask(event.target.value)}
                placeholder="مثال: أعد تقريراً يجمع بين سياسة الإجازات السنوية وأداء المبيعات الشهرية مع أبرز المخاطر والتوصيات."
                maxLength={4000}
                disabled={runBusy}
              />
            </div>

            <div className="workflow-suggestions">
              <span className="workflow-suggestions-label">أمثلة سريعة:</span>
              {FLOW_SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  className="suggestion-chip"
                  onClick={() => setTask(suggestion)}
                  disabled={runBusy}
                  title={suggestion}
                >
                  {truncate(suggestion, 48)}
                </button>
              ))}
            </div>

            <div className="workflow-composer-foot">
              <span className="field-hint">
                تُحفظ نقطة استئناف بعد كل مهمة فرعية، وأي أداة حساسة توقف التدفق بانتظار موافقتك.
              </span>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={runBusy || !composerWorkflowId || !task.trim()}
              >
                {runBusy ? <Loader2 size={16} className="spin" /> : <Play size={16} />}
                تشغيل التدفق
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="workflow-section">
        <div className="workflow-section-head">
          <div>
            <h2>
              <Users size={17} /> فرق العمل
            </h2>
            <p>كل تدفق يجمع وكيل مشرفاً وفريق تنفيذ. المشرف لا يكون ضمن فريق التنفيذ.</p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => {
              setEditingWorkflow(null);
              setWorkflowModalOpen(true);
            }}
          >
            <Plus size={15} /> إضافة تدفق
          </button>
        </div>

        {workflows.length === 0 ? (
          <div className="workflow-inline-empty">
            <p>لم يُنشأ أي تدفق بعد. ابدأ بتحديد مشرف وفريق تنفيذ.</p>
          </div>
        ) : (
          <div className="workflow-grid">
            {workflows.map((workflow) => (
              <article
                key={workflow.id}
                className={`workflow-card ${
                  workflow.id === composerWorkflowId ? "is-selected" : ""
                }`}
              >
                <div className="workflow-card-top">
                  <span className="workflow-card-icon">
                    <WorkflowIcon size={18} />
                  </span>
                  <div className="workflow-card-title">
                    <h3>{workflow.name}</h3>
                    <p>{workflow.description || "لم يُضف وصف لهذا التدفق بعد."}</p>
                  </div>
                  <span className="workflow-max-badge">{formatNumber(workflow.max_subtasks)} مهام</span>
                </div>

                <div className="workflow-role-block">
                  <div className="workflow-role-line">
                    <span className="workflow-role-label">
                      <Crown size={12} /> المشرف
                    </span>
                    <div className="workflow-person">
                      {workflow.supervisor && (
                        <AgentAvatar
                          icon={workflow.supervisor.icon}
                          color={workflow.supervisor.color}
                          size={28}
                        />
                      )}
                      <span>
                        <strong>{workflow.supervisor_name}</strong>
                        <small>{workflow.supervisor?.model ?? ""}</small>
                      </span>
                    </div>
                  </div>
                  <div className="workflow-role-line">
                    <span className="workflow-role-label">
                      <Users size={12} /> فريق التنفيذ
                    </span>
                    <div className="workflow-members-list">
                      {workflow.members.length === 0 ? (
                        <span className="workflow-missing-member">لا يوجد أعضاء متاحون</span>
                      ) : (
                        workflow.members.map((member) => (
                          <span
                            key={member.id}
                            className={`workflow-member-chip ${
                              member.name === "وكيل محذوف" ? "is-missing" : ""
                            }`}
                          >
                            <AgentAvatar icon={member.icon} color={member.color} size={22} />
                            {member.name}
                          </span>
                        ))
                      )}
                    </div>
                  </div>
                </div>

                <div className="workflow-card-meta">
                  <span>
                    <Activity size={12} /> {formatNumber(workflow.runs_count)} تشغيل مسجّل
                  </span>
                  {workflow.last_run_status && (
                    <span className={`wf-mini-status wf-mini-${workflow.last_run_status}`}>
                      آخر حالة: {WORKFLOW_STATUS_LABELS[workflow.last_run_status] ?? workflow.last_run_status}
                    </span>
                  )}
                </div>

                <div className="workflow-card-actions">
                  <button
                    type="button"
                    className="btn btn-primary btn-small"
                    onClick={() => {
                      setComposerWorkflowId(workflow.id);
                      window.setTimeout(
                        () => document.getElementById("composer-task")?.focus(),
                        30,
                      );
                    }}
                  >
                    <Play size={14} /> تشغيل
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    title="تعديل التدفق"
                    aria-label={`تعديل التدفق ${workflow.name}`}
                    onClick={() => {
                      setEditingWorkflow(workflow);
                      setWorkflowModalOpen(true);
                    }}
                  >
                    <Pencil size={16} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn danger"
                    title="حذف التدفق"
                    aria-label={`حذف التدفق ${workflow.name}`}
                    onClick={() => {
                      setWorkflowDeleteError("");
                      setWorkflowDeleteTarget(workflow);
                    }}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="workflow-section">
        <div className="workflow-section-head">
          <div>
            <h2>
              <ListChecks size={17} /> عمليات التشغيل ونقاط الحفظ
            </h2>
            <p>تتبّع خطة المشرف ومهام كل وكيل، واستأنف من آخر نقطة حفظ دون إعادة العمل المكتمل.</p>
          </div>
          {runs.length > 0 && (
            <span className="workflow-section-count">{formatNumber(runs.length)} عملية حديثة</span>
          )}
        </div>

        {runs.length === 0 ? (
          <div className="empty-panel workflow-empty-runs">
            <span className="empty-panel-icon">
              <WorkflowIcon size={28} />
            </span>
            <h2>لا توجد عمليات تشغيل بعد</h2>
            <p>اختر تدفقاً واكتب مهمة أعلاه لبدء أول تنسيق متعدد الوكلاء.</p>
          </div>
        ) : (
          <div className="workflow-run-list">{runs.map(renderWorkflowRun)}</div>
        )}
      </section>
    </>
  );

  const renderEvalsTab = () => (
    <>
      <section className="workflow-section">
        <div className="workflow-section-head">
          <div>
            <h2>
              <FlaskConical size={17} /> مجموعات التقييم والانحدار
            </h2>
            <p>
              حالات اختبار بكلمات مفتاحية متوقعة؛ شغّل المجموعة بعد أي تعديل لاكتشاف الانحدار
              مقارنة بخط الأساس.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-small"
            onClick={() => {
              setEditingEvalSet(null);
              setEvalModalOpen(true);
            }}
          >
            <Plus size={15} /> مجموعة تقييم جديدة
          </button>
        </div>

        {evalSets.length === 0 ? (
          <div className="empty-panel">
            <span className="empty-panel-icon">
              <FlaskConical size={28} />
            </span>
            <h2>لا توجد مجموعات تقييم بعد</h2>
            <p>
              أنشئ مجموعة اختبارات لوكيل أو تدفق، وشغّلها لتحديد خط أساس ثم قارن النتائج لاحقاً.
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setEditingEvalSet(null);
                setEvalModalOpen(true);
              }}
            >
              <Plus size={16} /> إنشاء أول مجموعة تقييم
            </button>
          </div>
        ) : (
          <div className="eval-set-grid">
            {evalSets.map((evalSet) => {
              const selected = evalSet.id === selectedSetId;
              const hasBaseline = Boolean(evalSet.baseline_run_id);
              return (
                <article
                  key={evalSet.id}
                  className={`eval-set-card ${selected ? "is-selected" : ""}`}
                >
                  <button
                    type="button"
                    className="eval-set-card-main"
                    onClick={() => setSelectedSetId(evalSet.id)}
                    aria-pressed={selected}
                  >
                    <div className="eval-set-card-top">
                      <span className={`eval-target-badge is-${evalSet.target_type}`}>
                        {evalSet.target_type === "workflow" ? (
                          <WorkflowIcon size={13} />
                        ) : (
                          <Bot size={13} />
                        )}
                        {evalSet.target_type === "workflow" ? "تدفق" : "وكيل"}
                      </span>
                      {evalSet.runs_count > 0 && evalSet.latest_regressions > 0 ? (
                        <span className="eval-regression-badge">
                          <TrendingDown size={12} /> {formatNumber(evalSet.latest_regressions)}{" "}
                          انحدار
                        </span>
                      ) : evalSet.runs_count > 0 && evalSet.latest_improvements > 0 ? (
                        <span className="eval-improve-badge">
                          <TrendingUp size={12} /> {formatNumber(evalSet.latest_improvements)}{" "}
                          تحسّن
                        </span>
                      ) : evalSet.runs_count > 0 ? (
                        <span className="eval-neutral-badge">
                          <Minus size={12} /> مستقر
                        </span>
                      ) : null}
                    </div>
                    <h3>{evalSet.name}</h3>
                    <p>{evalSet.description || "لم يُضف وصف لهذه المجموعة."}</p>
                    <span className="eval-target-name">
                      <Target size={13} /> {evalSet.target_name}
                    </span>
                    <div className="eval-set-stats">
                      <div>
                        <small>آخر نتيجة</small>
                        <strong>{formatPercent(evalSet.latest_pass_rate)}</strong>
                      </div>
                      <div>
                        <small>خط الأساس</small>
                        <strong>{hasBaseline ? formatPercent(evalSet.baseline_pass_rate) : "—"}</strong>
                      </div>
                      <div>
                        <small>الحالات</small>
                        <strong>{formatNumber(evalSet.cases.length)}</strong>
                      </div>
                      <div>
                        <small>التشغيلات</small>
                        <strong>{formatNumber(evalSet.runs_count)}</strong>
                      </div>
                    </div>
                  </button>
                  <div className="eval-set-card-actions">
                    <button
                      type="button"
                      className="icon-btn"
                      title="تعديل المجموعة"
                      aria-label={`تعديل مجموعة التقييم ${evalSet.name}`}
                      onClick={() => {
                        setEditingEvalSet(evalSet);
                        setEvalModalOpen(true);
                      }}
                    >
                      <Pencil size={15} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn danger"
                      title="حذف المجموعة"
                      aria-label={`حذف مجموعة التقييم ${evalSet.name}`}
                      onClick={() => {
                        setEvalDeleteError("");
                        setEvalDeleteTarget(evalSet);
                      }}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {selectedEvalSet ? (
        <section className="eval-detail">
          <div className="eval-detail-head">
            <div>
              <span className="page-eyebrow">تفاصيل المجموعة</span>
              <h2>{selectedEvalSet.name}</h2>
              <p>
                {selectedEvalSet.description ||
                  "لم يُضف وصف لهذه المجموعة. حالات الاختبار أدناه تُقيَّم بكلماتها المفتاحية المتوقعة."}
              </p>
              <div className="eval-detail-target">
                <span className={`eval-target-badge is-${selectedEvalSet.target_type}`}>
                  {selectedEvalSet.target_type === "workflow" ? (
                    <WorkflowIcon size={13} />
                  ) : (
                    <Bot size={13} />
                  )}
                  {selectedEvalSet.target_type === "workflow" ? "تدفق متعدد الوكلاء" : "وكيل واحد"}
                </span>
                <span>
                  <Target size={13} /> {selectedEvalSet.target_name}
                </span>
                {selectedEvalSet.last_run_at && (
                  <span>
                    <Clock size={13} /> آخر تشغيل {relativeTime(selectedEvalSet.last_run_at)}
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void runEvaluation(selectedEvalSet.id)}
              disabled={evalBusyId !== null}
            >
              {evalBusyId === selectedEvalSet.id ? (
                <Loader2 size={16} className="spin" />
              ) : (
                <Play size={16} />
              )}
              {evalBusyId === selectedEvalSet.id ? "جارٍ تشغيل الاختبارات…" : "تشغيل التقييم"}
            </button>
          </div>

          {selectedEvalSet.latest_regressions > 0 && (
            <div className="eval-alert is-danger" role="status">
              <TrendingDown size={19} />
              <div>
                <strong>رُصد انحدار في آخر تشغيل</strong>
                <p>
                  تراجعت {formatNumber(selectedEvalSet.latest_regressions)} حالة عن خط الأساس.
                  راجع الحالات المعلّمة «انحدار» أدناه قبل اعتماد أي تغييرات.
                </p>
              </div>
            </div>
          )}

          <div className="stats-grid eval-stats-grid">
            <div className="stat-card tone-teal">
              <span className="stat-icon">
                <Target size={19} />
              </span>
              <div className="stat-body">
                <small>أحدث نتيجة</small>
                <strong>{formatPercent(selectedEvalSet.latest_pass_rate)}</strong>
                <span>
                  {latestEvalRun
                    ? `متوسط الدرجة ${formatPercent(latestEvalRun.avg_score)}`
                    : "لم يُشغَّل التقييم بعد"}
                </span>
              </div>
            </div>
            <div className="stat-card tone-sky">
              <span className="stat-icon">
                <ShieldCheck size={19} />
              </span>
              <div className="stat-body">
                <small>خط الأساس</small>
                <strong>
                  {selectedEvalSet.baseline_run_id
                    ? formatPercent(selectedEvalSet.baseline_pass_rate)
                    : "—"}
                </strong>
                <span>
                  {selectedEvalSet.baseline_run_id
                    ? `التشغيل #${selectedEvalSet.baseline_run_id}`
                    : "يُعيَّن تلقائياً عند أول تشغيل"}
                </span>
              </div>
            </div>
            <div className="stat-card tone-green">
              <span className="stat-icon">
                <CheckCircle2 size={19} />
              </span>
              <div className="stat-body">
                <small>الحالات الناجحة</small>
                <strong>
                  {latestEvalRun
                    ? `${formatNumber(latestEvalRun.passed_count)}/${formatNumber(
                        latestEvalRun.total_count,
                      )}`
                    : "—"}
                </strong>
                <span>من أصل {formatNumber(selectedEvalSet.cases.length)} حالة اختبار</span>
              </div>
            </div>
            <div className="stat-card tone-amber">
              <span className="stat-icon">
                <TrendingDown size={19} />
              </span>
              <div className="stat-body">
                <small>الانحدارات</small>
                <strong>{formatNumber(selectedEvalSet.latest_regressions)}</strong>
                <span>
                  تحسّن {formatNumber(selectedEvalSet.latest_improvements)} · ثابت{" "}
                  {latestEvalRun?.regression.has_baseline
                    ? formatNumber(latestEvalRun.regression.unchanged)
                    : "—"}
                </span>
              </div>
            </div>
          </div>

          <details className="eval-cases-panel">
            <summary>
              <span>
                <ListChecks size={16} /> حالات الاختبار ({formatNumber(selectedEvalSet.cases.length)})
              </span>
              <small>عرض المهام والكلمات المفتاحية المتوقعة</small>
            </summary>
            <ul className="eval-cases-list">
              {selectedEvalSet.cases.map((item, index) => (
                <li key={item.id}>
                  <span className="eval-case-index">{index + 1}</span>
                  <div>
                    <p>{item.task}</p>
                    {item.expected_keywords.length > 0 ? (
                      <div className="eval-keyword-preview">
                        {item.expected_keywords.map((keyword) => (
                          <span key={keyword} className="keyword-chip">
                            {keyword}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="eval-no-keywords">يكفي اكتمال التنفيذ</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </details>

          <div className="eval-runs-head">
            <h3>سجل التشغيلات والمقارنة</h3>
            <span>{formatNumber(evalRuns.length)} عملية تقييم</span>
          </div>

          {evalLoading ? (
            <div className="workflows-state eval-state">
              <Loader2 size={22} className="spin" />
              <p>جارٍ تحميل سجل التقييم…</p>
            </div>
          ) : evalRuns.length === 0 ? (
            <div className="workflow-inline-empty">
              <p>
                لم يُشغَّل هذا التقييم بعد. اضغط «تشغيل التقييم» لتنفيذ جميع الحالات؛ يصبح أول
                تشغيل خط الأساس تلقائياً.
              </p>
            </div>
          ) : (
            <div className="eval-run-list">{evalRuns.map(renderEvaluationRun)}</div>
          )}
        </section>
      ) : (
        <div className="empty-panel">
          <span className="empty-panel-icon">
            <FlaskConical size={28} />
          </span>
          <h2>اختر مجموعة تقييم لعرض تفاصيلها</h2>
          <p>ستظهر هنا الحالات وخط الأساس وسجل التشغيلات ومقارنة الانحدار.</p>
        </div>
      )}
    </>
  );

  return (
    <div className="page-scroll">
      <div className="page-container workflows-page">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">التنسيق والتقييم</span>
            <h1>التدفقات</h1>
            <p>
              فرق من الوكلاء يقودها مشرف يوزّع المهام ويجمع النتائج، مع نقاط حفظ للاستئناف
              ومجموعات تقييم واختبارات انحدار.
            </p>
          </div>
          <div className="page-actions">
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => void refreshAll()}
              disabled={refreshing || loading}
            >
              <RefreshCw size={16} className={refreshing ? "spin" : ""} />
              تحديث
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                if (tab === "evals") {
                  setEditingEvalSet(null);
                  setEvalModalOpen(true);
                } else {
                  setEditingWorkflow(null);
                  setWorkflowModalOpen(true);
                }
              }}
            >
              <Plus size={17} />
              {tab === "evals" ? "مجموعة تقييم جديدة" : "تدفق جديد"}
            </button>
          </div>
        </header>

        <div className="workflows-summary">
          <span className="summary-chip">
            <WorkflowIcon size={15} /> {formatNumber(workflows.length)} تدفقات
          </span>
          <span className="summary-chip">
            <Activity size={15} /> {formatNumber(runs.length)} عملية تشغيل حديثة
          </span>
          <span className="summary-chip">
            <ShieldCheck size={15} /> نقاط حفظ تلقائية بعد كل مهمة
          </span>
          <span className="summary-chip">
            <FlaskConical size={15} /> {formatNumber(evalSets.length)} مجموعات تقييم
          </span>
        </div>

        <div className="workflow-tabs" role="tablist" aria-label="أقسام التدفقات والتقييم">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "flows"}
            className={`workflow-tab ${tab === "flows" ? "is-active" : ""}`}
            onClick={() => setTab("flows")}
          >
            <WorkflowIcon size={16} />
            التدفقات
            <span>{formatNumber(workflows.length)}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "evals"}
            className={`workflow-tab ${tab === "evals" ? "is-active" : ""}`}
            onClick={() => setTab("evals")}
          >
            <FlaskConical size={16} />
            التقييم والانحدار
            <span>{formatNumber(evalSets.length)}</span>
          </button>
        </div>

        {error && (
          <p className="inline-warning workflows-error" role="alert">
            <AlertTriangle size={15} /> {error}
          </p>
        )}

        {loading ? (
          <div className="workflows-state">
            <Loader2 size={26} className="spin" />
            <p>جارٍ تحميل التدفقات ومجموعات التقييم…</p>
          </div>
        ) : error && workflows.length === 0 && evalSets.length === 0 ? (
          <div className="workflows-state">
            <AlertTriangle size={26} />
            <p>{error}</p>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => void refreshAll()}
            >
              <RefreshCw size={15} /> إعادة المحاولة
            </button>
          </div>
        ) : tab === "flows" ? (
          renderFlowsTab()
        ) : (
          renderEvalsTab()
        )}
      </div>

      <WorkflowFormModal
        open={workflowModalOpen}
        workflow={editingWorkflow}
        agents={agents}
        onClose={() => {
          setWorkflowModalOpen(false);
          setEditingWorkflow(null);
        }}
        onSaved={handleWorkflowSaved}
      />

      <EvaluationSetFormModal
        open={evalModalOpen}
        evaluationSet={editingEvalSet}
        workflows={workflows}
        agents={agents}
        onClose={() => {
          setEvalModalOpen(false);
          setEditingEvalSet(null);
        }}
        onSaved={handleEvalSaved}
      />

      {workflowDeleteTarget && (
        <div
          className="modal-overlay"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !workflowDeleting) {
              setWorkflowDeleteTarget(null);
            }
          }}
        >
          <div
            className="modal confirm-modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-workflow-title"
          >
            <div className="confirm-icon">
              <AlertTriangle size={24} />
            </div>
            <h2 id="delete-workflow-title">حذف التدفق «{workflowDeleteTarget.name}»؟</h2>
            <p>
              سيُحذف تعريف التدفق نهائياً، وتبقى عمليات التشغيل السابقة وسجلات الوكلاء محفوظة في
              الصفحة وسجل التنفيذ.
            </p>
            {workflowDeleteError && (
              <p className="form-error" role="alert">
                {workflowDeleteError}
              </p>
            )}
            <div className="confirm-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setWorkflowDeleteTarget(null)}
                disabled={workflowDeleting}
              >
                إلغاء
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void confirmDeleteWorkflow()}
                disabled={workflowDeleting}
              >
                {workflowDeleting && <Loader2 size={16} className="spin" />}
                حذف التدفق
              </button>
            </div>
          </div>
        </div>
      )}

      {evalDeleteTarget && (
        <div
          className="modal-overlay"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !evalDeleting) {
              setEvalDeleteTarget(null);
            }
          }}
        >
          <div
            className="modal confirm-modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-eval-title"
          >
            <div className="confirm-icon">
              <AlertTriangle size={24} />
            </div>
            <h2 id="delete-eval-title">حذف مجموعة التقييم «{evalDeleteTarget.name}»؟</h2>
            <p>ستُحذف المجموعة مع جميع عمليات التقييم وخط الأساس المرتبط بها نهائياً.</p>
            {evalDeleteError && (
              <p className="form-error" role="alert">
                {evalDeleteError}
              </p>
            )}
            <div className="confirm-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setEvalDeleteTarget(null)}
                disabled={evalDeleting}
              >
                إلغاء
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void confirmDeleteEval()}
                disabled={evalDeleting}
              >
                {evalDeleting && <Loader2 size={16} className="spin" />}
                حذف المجموعة
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
