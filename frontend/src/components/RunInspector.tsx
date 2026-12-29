import { useState, type ReactNode } from "react";
import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  Code2,
  Coins,
  Cpu,
  Clock,
  Hash,
  ListTree,
  Puzzle,
  ShieldCheck,
  Workflow,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import type { Provider, Run, SkillInfo, ToolInfo, TraceStep } from "../types";
import {
  formatCost,
  formatDateTime,
  formatDuration,
  formatNumber,
  prettyJson,
  providerTitle,
  statusLabel,
  stepTypeLabel,
} from "../lib/format";
import { ApprovalCard } from "./ApprovalCard";
import { RunFeedback } from "./RunFeedback";

export function StatusPill({ status, small = false }: { status: string; small?: boolean }) {
  const completed = status === "completed";
  const awaiting = status === "awaiting_approval";
  return (
    <span
      className={`status-pill ${completed ? "is-success" : awaiting ? "is-warn" : "is-danger"} ${
        small ? "is-small" : ""
      }`}
    >
      {completed ? <CheckCircle2 size={13} /> : awaiting ? <Clock size={13} /> : <XCircle size={13} />}
      {statusLabel(status)}
    </span>
  );
}

function stepIcon(step: TraceStep): ReactNode {
  if (step.type === "tool") return <Wrench size={14} />;
  if (step.type === "approval") return <ShieldCheck size={14} />;
  if (step.type === "final") return <CheckCircle2 size={14} />;
  if (step.type === "error") return <AlertTriangle size={14} />;
  return <Brain size={14} />;
}

function prettyMaybe(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function TraceStepItem({
  step,
  last,
  skills,
}: {
  step: TraceStep;
  last: boolean;
  skills: SkillInfo[];
}) {
  const [expanded, setExpanded] = useState(false);
  const isTool = step.type === "tool" || step.type === "approval";
  const meta = step.meta ?? {};
  const hasExpandable = isTool && (step.input !== undefined || step.output_preview);
  const mountedSkillIds = Array.isArray(meta.skills)
    ? meta.skills.map((value) => String(value))
    : [];
  const skippedSkills = Array.isArray(meta.skills_skipped)
    ? (meta.skills_skipped as Record<string, unknown>[])
    : [];
  const skillName = (skillId: string) => skills.find((skill) => skill.id === skillId)?.name ?? skillId;
  const skippedLabel = (item: Record<string, unknown>) =>
    String(item.skill ?? item.id ?? "مهارة") + (item.reason ? `: ${String(item.reason)}` : "");
  const screenshotImages = Array.isArray(meta.images)
    ? (meta.images as unknown[])
        .filter(
          (item): item is Record<string, unknown> =>
            Boolean(item) && typeof item === "object",
        )
        .map((item) => ({
          id: String(item.id ?? ""),
          filename: String(item.filename ?? "screenshot.png"),
        }))
        .filter((item) => item.id.length > 0)
    : [];
  return (
    <li className={`trace-item trace-item-${step.status} ${last ? "is-last" : ""}`}>
      <div className="trace-rail">
        <span className="trace-node">{stepIcon(step)}</span>
        {!last && <span className="trace-line" />}
      </div>
      <div className="trace-content">
        <div className="trace-kicker-row">
          <span className="trace-kicker">{stepTypeLabel(step)}</span>
          <span className="trace-duration">{formatDuration(step.duration_ms)}</span>
        </div>
        <h4>{step.title}</h4>
        <p>{step.detail}</p>
        {screenshotImages.length > 0 && (
          <div className="trace-screenshots" aria-label="لقطات الشاشة الملتقطة">
            {screenshotImages.map((image) => {
              const url = `/api/attachments/${encodeURIComponent(image.id)}/image`;
              return (
                <a
                  key={image.id}
                  className="trace-screenshot"
                  href={url}
                  target="_blank"
                  rel="noreferrer noopener"
                  title="فتح لقطة الشاشة بالحجم الكامل"
                >
                  <img src={url} alt={`لقطة شاشة: ${image.filename}`} loading="lazy" />
                  <span dir="ltr">{image.filename}</span>
                </a>
              );
            })}
          </div>
        )}
        {step.type === "llm" && (
          <div className="trace-inline-meta">
            <span>
              <Cpu size={12} /> {String(meta.model ?? "")}
            </span>
            <span>إدخال {formatNumber(Number(meta.input_tokens ?? 0))}</span>
            <span>إخراج {formatNumber(Number(meta.output_tokens ?? 0))}</span>
            {Number(meta.max_output_tokens ?? 0) > 0 && (
              <span>سقف الإخراج {formatNumber(Number(meta.max_output_tokens))}</span>
            )}
          </div>
        )}
        {step.type === "llm" && (mountedSkillIds.length > 0 || skippedSkills.length > 0) && (
          <div className="trace-skills-row">
            {mountedSkillIds.length > 0 && (
              <span className="trace-skills-list">
                <Puzzle size={12} />
                مهارات مركّبة:
                {mountedSkillIds.map((skillId) => (
                  <span key={skillId} className="trace-skill-chip">
                    {skillName(skillId)}
                  </span>
                ))}
              </span>
            )}
            {skippedSkills.length > 0 && (
              <span
                className="trace-skills-skipped"
                title={skippedSkills.map(skippedLabel).join("\n")}
              >
                <AlertTriangle size={12} />
                مهارات مستبعدة: {skippedSkills.map(skippedLabel).join("، ")}
              </span>
            )}
          </div>
        )}
        {hasExpandable && (
          <>
            <button
              type="button"
              className="trace-expand"
              onClick={() => setExpanded((value) => !value)}
              aria-expanded={expanded}
            >
              <Code2 size={13} />
              {expanded ? "إخفاء المدخلات والمخرجات" : "عرض المدخلات والمخرجات"}
              <ChevronDown size={14} className={expanded ? "is-rotated" : ""} />
            </button>
            {expanded && (
              <div className="trace-raw">
                {step.input !== undefined && (
                  <div>
                    <span className="raw-label">المدخلات</span>
                    <pre dir="ltr">{prettyJson(step.input)}</pre>
                  </div>
                )}
                {step.output_preview && (
                  <div>
                    <span className="raw-label">مخرجات الأداة (مقتطف)</span>
                    <pre dir="ltr">{prettyMaybe(step.output_preview)}</pre>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </li>
  );
}

interface RunInspectorProps {
  run: Run | null;
  providers: Provider[];
  tools: ToolInfo[];
  skills?: SkillInfo[];
  loading?: boolean;
  onClose?: () => void;
  variant?: "panel" | "drawer";
  onDecideApproval?: (
    runId: number,
    decision: "approve" | "reject",
    note: string,
  ) => void | Promise<void>;
  approvalBusy?: boolean;
  approvalError?: string;
  onRunUpdated?: (run: Run) => void;
}

export function RunInspector({
  run,
  providers,
  tools,
  skills = [],
  loading = false,
  onClose,
  variant = "panel",
  onDecideApproval,
  approvalBusy = false,
  approvalError = "",
  onRunUpdated,
}: RunInspectorProps) {
  const totalTokens = run ? run.input_tokens + run.output_tokens : 0;
  const inputShare = totalTokens ? Math.round((run!.input_tokens / totalTokens) * 100) : 0;
  const [copied, setCopied] = useState(false);

  const copyTrace = async () => {
    if (!run) return;
    const text = run.steps
      .map((step, index) => `${index + 1}. [${stepTypeLabel(step)}] ${step.title}: ${step.detail}`)
      .join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className={`inspector inspector-${variant}`} aria-label="أثر التنفيذ">
      <div className="inspector-head">
        <div className="inspector-title">
          <span className="inspector-title-icon">
            <Activity size={17} />
          </span>
          <div>
            <strong>أثر التنفيذ</strong>
          </div>
        </div>
        {onClose && (
          <button className="icon-btn" onClick={onClose} aria-label="إغلاق أثر التنفيذ">
            <X size={18} />
          </button>
        )}
      </div>

      <div className="inspector-body">
        {loading && (
          <div className="inspector-empty">
            <span className="spinner" aria-hidden="true" />
            <h3>جارٍ تحميل أثر التنفيذ…</h3>
          </div>
        )}

        {!loading && !run && (
          <div className="inspector-empty">
            <span className="inspector-empty-icon">
              <ListTree size={24} />
            </span>
            <h3>لا يوجد تنفيذ محدد</h3>
            <p>شغّل مهمة أو اختر تنفيذًا من السجل لعرض أثره.</p>
          </div>
        )}

        {!loading && run && (
          <>
            <section className="run-hero">
              <div className="run-hero-top">
                <span className="run-number">
                  <Hash size={14} />
                  تنفيذ {run.id}
                </span>
                <StatusPill status={run.status} small />
              </div>
              <h3>{run.agent_name}</h3>
              <p className="run-task">{run.task}</p>
              <div className="run-time">
                <Clock size={13} />
                {formatDateTime(run.created_at)}
              </div>
              {run.workflow_run_id && (
                <div className="run-time">
                  <Workflow size={13} />
                  مهمة فرعية ضمن التنسيق متعدد الوكلاء #{run.workflow_run_id}
                  {run.workflow_step_index !== null && run.workflow_step_index !== undefined
                    ? ` · الخطوة ${run.workflow_step_index + 1}`
                    : ""}
                </div>
              )}
            </section>

            {run.status === "awaiting_approval" && run.pending_approval && (
              <ApprovalCard
                key={`${run.id}-${run.pending_approval.tool_call_id}`}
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

            <section className="inspector-card token-card">
              <div className="card-head-row">
                <h4>تفصيل الرموز (Tokens)</h4>
                <span>{formatNumber(totalTokens)}</span>
              </div>
              <div className="token-bar" aria-hidden="true">
                <span className="token-bar-input" style={{ width: `${inputShare}%` }} />
                <span className="token-bar-output" style={{ width: `${100 - inputShare}%` }} />
              </div>
              <div className="token-legend">
                <span>
                  <i className="legend-dot legend-input" />
                  الإدخال: <b>{formatNumber(run.input_tokens)}</b>
                </span>
                <span>
                  <i className="legend-dot legend-output" />
                  الإخراج: <b>{formatNumber(run.output_tokens)}</b>
                </span>
              </div>
            </section>

            <section className="inspector-card cost-card">
              <div className="cost-row">
                <div>
                  <small>التكلفة التقديرية</small>
                  <strong>{formatCost(run.cost_usd, run.provider)}</strong>
                </div>
                <span className="cost-icon">
                  <Coins size={19} />
                </span>
              </div>
              <div className="cost-meta">
                <span>
                  المزوّد: <b>{providerTitle(providers, run.provider)}</b>
                </span>
                <span>
                  النموذج: <code dir="ltr">{run.model}</code>
                </span>
              </div>
            </section>

            {run.error && (
              <section className="inspector-error" role="alert">
                <AlertTriangle size={17} />
                <div>
                  <strong>سبب عدم اكتمال التنفيذ</strong>
                  <p>{run.error}</p>
                </div>
              </section>
            )}

            {run.final_output && (
              <section className="inspector-output">
                <div className="card-head-row">
                  <h4>الإجابة النهائية</h4>
                  <span>{formatNumber(run.final_output.length)} حرفًا</span>
                </div>
                <p>{run.final_output}</p>
                {run.output_truncated && (
                  <div className="inspector-truncated-note" role="status">
                    <AlertTriangle size={13} />
                    <span>
                      وصلت الإجابة إلى سقف رموز الإخراج؛ ارفع السقف من إعدادات الوكيل للحصول على رد
                      أطول.
                    </span>
                  </div>
                )}
              </section>
            )}

            <RunFeedback run={run} showNote onChange={onRunUpdated} />

            <section className="trace-section">
              <div className="card-head-row">
                <h3>تسلسل التنفيذ</h3>
                <button type="button" className="ghost-mini-btn" onClick={copyTrace}>
                  {copied ? "تم النسخ" : "نسخ الأثر"}
                </button>
              </div>
              <p className="trace-intro">{formatNumber(run.steps.length)} خطوات مسجّلة.</p>
              <ol className="trace-list">
                {run.steps.map((step, index) => (
                  <TraceStepItem
                    key={`${step.type}-${index}`}
                    step={step}
                    last={index === run.steps.length - 1}
                    skills={skills}
                  />
                ))}
              </ol>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
