import { useState } from "react";
import {
  AlertTriangle,
  Check,
  Clock,
  FolderOpen,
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
  const isBuiltin = approval.integration_kind === "builtin";
  const isMcp = approval.integration_kind === "mcp";
  const kindLabel = integrationKindLabel(approval.integration_kind);
  const kindClass = isBuiltin ? "is-builtin" : isMcp ? "is-mcp" : "is-rest";
  const args = approval.arguments ?? {};
  const isFileCreate = isBuiltin && approval.tool_name === "file_create";
  const isFileEdit = isBuiltin && approval.tool_name === "file_edit";
  const isFileAction = isFileCreate || isFileEdit;
  const filePath = typeof args.path === "string" ? args.path : "";
  const fileContent = typeof args.content === "string" ? args.content : "";
  const oldText = typeof args.old_text === "string" ? args.old_text : "";
  const newText = typeof args.new_text === "string" ? args.new_text : "";
  const replaceAll = Boolean(args.replace_all);

  return (
    <section className="approval-card" aria-label="طلب موافقة بشرية على تنفيذ أداة">
      <div className="approval-head">
        <span className={`approval-icon ${kindClass}`}>
          <ShieldAlert size={20} />
        </span>
        <div className="approval-title">
          <span className="approval-kicker">
            <ShieldCheck size={13} /> موافقة بشرية مطلوبة قبل التنفيذ
          </span>
          <h3>{approval.tool_title || approval.tool_name}</h3>
          <p>
            {isBuiltin
              ? `أداة داخلية ضمن «${approval.integration_name}»`
              : `تكامل «${approval.integration_name}» عبر ${kindLabel}`}
            <code dir="ltr">{approval.tool_name}</code>
          </p>
        </div>
        <span className={`approval-kind ${kindClass}`}>{kindLabel}</span>
      </div>

      <p className="approval-reason">{approval.reason}</p>

      {isFileAction ? (
        <div className="approval-file-preview">
          {approval.files_dir && (
            <>
              <span className="approval-label with-icon">
                <FolderOpen size={13} /> المجلد الفعّال لملفات المعرفة على هذا الجهاز
              </span>
              <code className="approval-file-dir" dir="ltr">
                {approval.files_dir}
              </code>
            </>
          )}
          <span className="approval-label">الملف المستهدف داخل هذا المجلد</span>
          <code className="approval-file-path" dir="ltr">
            {filePath || "(غير محدد)"}
          </code>
          {isFileCreate ? (
            <>
              <span className="approval-label">
                محتوى الملف الجديد ({fileContent.length} حرفاً)
              </span>
              <pre className="approval-file-content" dir="auto">
                {fileContent || "(ملف فارغ)"}
              </pre>
            </>
          ) : (
            <>
              <span className="approval-label">
                {replaceAll
                  ? "المقطع الذي سيُستبدل في جميع التكرارات"
                  : "المقطع الأصلي الذي سيُستبدل"}
              </span>
              <pre className="approval-file-content is-old" dir="auto">
                {oldText || "(غير محدد)"}
              </pre>
              <span className="approval-label">النص الجديد بعد التعديل</span>
              <pre className="approval-file-content is-new" dir="auto">
                {newText || "(فارغ — حذف المقطع الأصلي)"}
              </pre>
            </>
          )}
        </div>
      ) : (
        <div className="approval-arguments">
          <span className="approval-label">
            {isBuiltin
              ? "تفاصيل العملية التي ستنفّذها الأداة"
              : "الوسائط التي سيُرسلها الوكيل إلى الأداة الخارجية"}
          </span>
          <pre dir="ltr">{prettyJson(args)}</pre>
        </div>
      )}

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
              placeholder={
                isBuiltin
                  ? "مثال: عدّل الصياغة فقط، أو نفّذ العملية كما هي"
                  : "مثال: المبلغ غير صحيح، أو نفّذ العملية كما هي"
              }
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
              {isBuiltin ? "الموافقة وتنفيذ العملية" : "الموافقة وتنفيذ الأداة"}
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
            {isBuiltin
              ? "لن يُنفَّذ أي تغيير على الملفات قبل موافقتك. عند الرفض يُبلَّغ النموذج بالسبب ويكمل إجابته دون تعديل أي ملف. وعند تعديل ملف تُحفظ نسخة احتياطية من محتواه السابق."
              : "لن تُرسل أي بيانات إلى الخدمة الخارجية قبل موافقتك. عند الرفض يُبلَّغ النموذج بالسبب ويكمل إجابته دون تنفيذ العملية."}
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
