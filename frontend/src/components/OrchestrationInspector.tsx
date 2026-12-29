import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  Circle,
  Clock,
  Coins,
  Crown,
  Hash,
  ListChecks,
  Loader2,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Users,
  Workflow,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import type { Agent, WorkflowRun, WorkflowStepStatus } from "../types";
import {
  formatCost,
  formatDateTime,
  formatDuration,
  formatNumber,
  statusLabel,
} from "../lib/format";
import { AgentAvatar } from "./AgentAvatar";
import { ApprovalCard } from "./ApprovalCard";
import { MarkdownContent } from "./MarkdownContent";
import { StatusPill } from "./RunInspector";

interface OrchestrationInspectorProps {
  run: WorkflowRun | null;
  agents: Agent[];
  loading?: boolean;
  variant?: "panel" | "drawer";
  onClose?: () => void;
  onDecideApproval?: (
    runId: number,
    decision: "approve" | "reject",
    note: string,
  ) => void | Promise<void>;
  approvalBusy?: boolean;
  approvalError?: string;
  onResume?: (runId: number) => void | Promise<void>;
  resumeBusy?: boolean;
  resumeError?: string;
  onOpenRun?: (runId: number) => void;
}

const STEP_STATUS_LABELS: Record<WorkflowStepStatus, string> = {
  pending: "بانتظار الدور",
  awaiting_approval: "بانتظار الموافقة",
  completed: "مكتملة",
  failed: "فشلت",
};

function StepStatusIcon({ status }: { status: WorkflowStepStatus }) {
  if (status === "completed") return <CheckCircle2 size={18} />;
  if (status === "failed") return <XCircle size={18} />;
  if (status === "awaiting_approval") return <Clock size={18} />;
  return <Circle size={17} />;
}

export function OrchestrationInspector({
  run,
  agents,
  loading = false,
  variant = "panel",
  onClose,
  onDecideApproval,
  approvalBusy = false,
  approvalError = "",
  onResume,
  resumeBusy = false,
  resumeError = "",
  onOpenRun,
}: OrchestrationInspectorProps) {
  const totalTokens = run ? run.input_tokens + run.output_tokens : 0;
  const progress =
    run && run.total_steps > 0
      ? Math.round((run.completed_steps / run.total_steps) * 100)
      : run && run.status === "completed"
        ? 100
        : 0;
  const supervisor = run ? agents.find((agent) => agent.id === run.supervisor_id) : undefined;
  const teamMembers = run
    ? Array.from(
        new Map(
          run.plan.map((step) => [
            step.agent_id,
            {
              id: step.agent_id,
              name: step.agent_name,
              agent: agents.find((agent) => agent.id === step.agent_id),
            },
          ]),
        ).values(),
      )
    : [];

  return (
    <div
      className={`inspector inspector-${variant} orchestration-inspector`}
      aria-label="أثر التنسيق متعدد الوكلاء"
    >
      <div className="inspector-head">
        <div className="inspector-title">
          <span className="inspector-title-icon">
            <Workflow size={17} />
          </span>
          <div>
            <strong>أثر التنسيق متعدد الوكلاء</strong>
          </div>
        </div>
        {onClose && (
          <button className="icon-btn" onClick={onClose} aria-label="إغلاق أثر التنسيق">
            <X size={18} />
          </button>
        )}
      </div>

      <div className="inspector-body">
        {loading && (
          <div className="inspector-empty">
            <span className="spinner" aria-hidden="true" />
            <h3>جارٍ تحميل أثر التنسيق…</h3>
          </div>
        )}

        {!loading && !run && (
          <div className="inspector-empty">
            <span className="inspector-empty-icon">
              <ListChecks size={24} />
            </span>
            <h3>لا يوجد تنسيق محدد</h3>
            <p>فعّل تعدد الوكلاء من المحادثة وأرسل مهمة لعرض خطة المنسّق ونتائج الفريق.</p>
          </div>
        )}

        {!loading && run && (
          <>
            <section className="run-hero orchestration-hero">
              <div className="run-hero-top">
                <span className="run-number">
                  <Workflow size={14} />
                  تنسيق {run.id}
                </span>
                <StatusPill status={run.status} small />
              </div>
              <h3>{run.supervisor_name}</h3>
              <p className="run-task">{run.task}</p>
              <div className="run-time">
                <Clock size={13} />
                {formatDateTime(run.created_at)}
                {run.origin === "chat" && (
                  <>
                    {" · "}
                    <span>أُرسلت من المحادثة</span>
                  </>
                )}
              </div>
              <div className="orchestration-team-row">
                <span className="orchestration-team-role">
                  <Crown size={12} /> المنسّق
                </span>
                <span className="orchestration-team-chip is-supervisor">
                  <AgentAvatar
                    icon={supervisor?.icon ?? "sparkles"}
                    color={supervisor?.color ?? "teal"}
                    size={22}
                  />
                  {run.supervisor_name}
                </span>
                {teamMembers.length > 0 && (
                  <>
                    <span className="orchestration-team-role">
                      <Users size={12} /> الفريق
                    </span>
                    {teamMembers.map((member) => (
                      <span key={member.id} className="orchestration-team-chip">
                        <AgentAvatar
                          icon={member.agent?.icon ?? "bot"}
                          color={member.agent?.color ?? "teal"}
                          size={22}
                        />
                        {member.name}
                      </span>
                    ))}
                  </>
                )}
              </div>
            </section>

            {run.status === "awaiting_approval" && run.pending_approval && (
              <ApprovalCard
                key={`${run.id}-${run.pending_approval.tool_call_id}-${run.pending_run_id ?? ""}`}
                approval={run.pending_approval}
                busy={approvalBusy}
                error={approvalError}
                readOnly={!onDecideApproval}
                onApprove={
                  onDecideApproval
                    ? (note) => onDecideApproval(run.id, "approve", note)
                    : undefined
                }
                onReject={
                  onDecideApproval
                    ? (note) => onDecideApproval(run.id, "reject", note)
                    : undefined
                }
              />
            )}

            {run.status === "awaiting_approval" && !run.pending_approval && (
              <section className="inspector-error orchestration-resume-box" role="status">
                <ShieldCheck size={17} />
                <div>
                  <strong>نقطة الحفظ محفوظة</strong>
                  <p>
                    إن كان قرار الموافقة قد حُسم من مكان آخر، يمكنك متابعة التنسيق من آخر نقطة
                    حفظ ليلتقط النتيجة النهائية.
                  </p>
                  {onResume && (
                    <button
                      type="button"
                      className="btn btn-primary btn-small"
                      onClick={() => void onResume(run.id)}
                      disabled={resumeBusy}
                    >
                      {resumeBusy ? (
                        <Loader2 size={14} className="spin" />
                      ) : (
                        <RotateCcw size={14} />
                      )}
                      متابعة التنسيق
                    </button>
                  )}
                </div>
              </section>
            )}

            {(run.status === "failed" || run.status === "running") && (
              <section className="inspector-error orchestration-resume-box" role="status">
                <RotateCcw size={17} />
                <div>
                  <strong>نقطة الاستئناف محفوظة</strong>
                  <p>
                    {run.status === "failed"
                      ? "يمكنك استئناف التنسيق من المهمة المتوقفة دون إعادة المهام المكتملة."
                      : "إذا انقطع التنفيذ يمكنك متابعة التنسيق من آخر نقطة حفظ."}
                  </p>
                  {onResume && (
                    <button
                      type="button"
                      className="btn btn-primary btn-small"
                      onClick={() => void onResume(run.id)}
                      disabled={resumeBusy}
                    >
                      {resumeBusy ? (
                        <Loader2 size={14} className="spin" />
                      ) : (
                        <RotateCcw size={14} />
                      )}
                      استئناف من نقطة الحفظ
                    </button>
                  )}
                </div>
              </section>
            )}

            {resumeError && (
              <p className="orchestration-action-error" role="alert">
                <AlertTriangle size={13} /> {resumeError}
              </p>
            )}

            <div className="inspector-metrics">
              <div className="mini-metric">
                <span className="mini-metric-icon">
                  <Clock size={15} />
                </span>
                <small>المدة</small>
                <strong>{formatDuration(run.duration_ms)}</strong>
              </div>
              <div className="mini-metric">
                <span className="mini-metric-icon">
                  <Brain size={15} />
                </span>
                <small>استدعاءات النموذج</small>
                <strong>{formatNumber(run.llm_calls)}</strong>
              </div>
              <div className="mini-metric">
                <span className="mini-metric-icon">
                  <Wrench size={15} />
                </span>
                <small>استدعاءات الأدوات</small>
                <strong>{formatNumber(run.tool_calls)}</strong>
              </div>
              <div className="mini-metric">
                <span className="mini-metric-icon">
                  <Hash size={15} />
                </span>
                <small>إجمالي الرموز</small>
                <strong>{formatNumber(totalTokens)}</strong>
              </div>
            </div>

            <section className="inspector-card orchestration-cost-card">
              <div className="cost-row">
                <div>
                  <small>التكلفة التقديرية</small>
                  <strong>{formatCost(run.cost_usd)}</strong>
                </div>
                <span className="cost-icon">
                  <Coins size={19} />
                </span>
              </div>
              <div className="cost-meta">
                <span>
                  المهام المكتملة:{" "}
                  <b>
                    {formatNumber(run.completed_steps)}/{formatNumber(run.total_steps)}
                  </b>
                </span>
                <span>
                  الحالة: <b>{statusLabel(run.status)}</b>
                </span>
              </div>
            </section>

            {run.error && (
              <section className="inspector-error" role="alert">
                <AlertTriangle size={17} />
                <div>
                  <strong>سبب عدم اكتمال التنسيق</strong>
                  <p>{run.error}</p>
                </div>
              </section>
            )}

            <section className="trace-section orchestration-plan-section">
              <div className="card-head-row">
                <h3>
                  <ListChecks size={16} /> خطة المنسّق وتوزيع المهام
                </h3>
                <span>
                  {formatNumber(run.completed_steps)}/{formatNumber(run.total_steps)} مهام
                </span>
              </div>
              {run.total_steps > 0 && (
                <div className="workflow-progress-row" aria-label="تقدم التنسيق">
                  <div className="workflow-progress">
                    <span style={{ width: `${progress}%` }} />
                  </div>
                  <span>{progress}%</span>
                </div>
              )}
              {run.plan.length === 0 ? (
                <p className="trace-intro">
                  لم تُسجّل خطة توزيع بعد. ستظهر مهام الفريق هنا فور بدء التخطيط.
                </p>
              ) : (
                <ol className="workflow-plan-list orchestration-plan-list">
                  {run.plan.map((step) => {
                    const agent = agents.find((item) => item.id === step.agent_id);
                    return (
                      <li
                        key={`${run.id}-${step.index}`}
                        className={`workflow-plan-step step-${step.status}`}
                      >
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
                            {step.run_id && onOpenRun && (
                              <button
                                type="button"
                                className="ghost-mini-btn"
                                onClick={() => onOpenRun(step.run_id as number)}
                              >
                                <Activity size={13} /> عرض أثر الوكيل
                              </button>
                            )}
                          </div>
                          {step.rationale && (
                            <p className="plan-step-rationale">{step.rationale}</p>
                          )}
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
            </section>

            {run.final_output && (
              <section className="inspector-output orchestration-final-output">
                <div className="card-head-row">
                  <h4>
                    <Sparkles size={15} /> الإجابة النهائية المنسّقة
                  </h4>
                  <span>{formatNumber(run.final_output.length)} حرفاً</span>
                </div>
                <div className="workflow-markdown">
                  <MarkdownContent content={run.final_output} />
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
