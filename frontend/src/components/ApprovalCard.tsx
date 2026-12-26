import { useState } from "react";
import {
  AlertTriangle,
  Check,
  Clock,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import type { PendingApproval } from "../types";
import { formatDateTime, integrationKindLabel, prettyJson } from "../lib/format";

interface ApprovalCardProps {
  approval: PendingApproval;
  busy?: boolean;
  error?: string;
  readOnly?: boolean;
  readOnlyHint?: string;
  onApprove?: (note: string) => void | Promise<void>;
  onReject?: (note: string) => void | Promise<void>;
}

export function ApprovalCard({
  approval,
  busy = false,
  error = "",
  readOnly = false,
  readOnlyHint = "يمكنك اتخاذ القرار من بطاقة المحادثة أو من سجل التنفيذ.",
  onApprove,
  onReject,
}: ApprovalCardProps) {
  const [note, setNote] = useState("");
  const isMcp = approval.integration_kind === "mcp";
  const kindLabel = integrationKindLabel(approval.integration_kind);

  return (
    <section className="approval-card" aria-label="طلب موافقة بشرية على أداة خارجية">
      <div className="approval-head">
        <span className={`approval-icon ${isMcp ? "is-mcp" : "is-rest"}`}>
          <ShieldAlert size={20} />
        </span>
        <div className="approval-title">
          <span className="approval-kicker">
            <ShieldCheck size={13} /> موافقة بشرية مطلوبة قبل التنفيذ
          </span>
          <h3>{approval.tool_title || approval.tool_name}</h3>
          <p>
            تكامل «{approval.integration_name}» عبر {kindLabel}
            <code dir="ltr">{approval.tool_name}</code>
          </p>
        </div>
        <span className={`approval-kind ${isMcp ? "is-mcp" : "is-rest"}`}>{kindLabel}</span>
      </div>

      <p className="approval-reason">{approval.reason}</p>

      <div className="approval-arguments">
        <span className="approval-label">
          الوسائط التي سيُرسلها الوكيل إلى الأداة الخارجية
        </span>
        <pre dir="ltr">{prettyJson(approval.arguments ?? {})}</pre>
      </div>

      {!readOnly && (
        <>
          <div className="approval-note">
            <label htmlFor={`approval-note-${approval.tool_call_id}`}>
              ملاحظة اختيارية تُسجَّل مع قرارك
            </label>
            <input
              id={`approval-note-${approval.tool_call_id}`}
              className="text-input"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="مثال: المبلغ غير صحيح، أو نفّذ العملية كما هي"
              maxLength={500}
              disabled={busy}
            />
          </div>
          <div className="approval-actions">
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void onApprove?.(note)}
              disabled={busy || !onApprove}
            >
              {busy ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
              الموافقة وتنفيذ الأداة
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-small approval-reject-btn"
              onClick={() => void onReject?.(note)}
              disabled={busy || !onReject}
            >
              <X size={15} />
              رفض العملية
            </button>
            <span className="approval-time" title={formatDateTime(approval.requested_at)}>
              <Clock size={13} /> طُلب في {formatDateTime(approval.requested_at)}
            </span>
          </div>
          <p className="approval-hint">
            <ShieldCheck size={13} />
            لن تُرسل أي بيانات إلى الخدمة الخارجية قبل موافقتك. عند الرفض يُبلَّغ النموذج بالسبب
            ويكمل إجابته دون تنفيذ العملية.
          </p>
        </>
      )}

      {readOnly && (
        <p className="approval-hint">
          <ShieldCheck size={13} />
          {readOnlyHint}
        </p>
      )}

      {error && (
        <p className="approval-error" role="alert">
          <AlertTriangle size={15} /> {error}
        </p>
      )}
    </section>
  );
}
