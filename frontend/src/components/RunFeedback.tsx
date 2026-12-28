import { useEffect, useState } from "react";
import { Check, Loader2, ThumbsDown, ThumbsUp } from "lucide-react";
import type { Run } from "../types";
import { api, ApiError } from "../lib/api";

interface RunFeedbackProps {
  run: Run;
  compact?: boolean;
  showNote?: boolean;
  onChange?: (run: Run) => void;
}

export function RunFeedback({ run, compact = false, showNote = false, onChange }: RunFeedbackProps) {
  const [rating, setRating] = useState<1 | -1 | null>(run.feedback?.rating ?? null);
  const [note, setNote] = useState(run.feedback?.note ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setRating(run.feedback?.rating ?? null);
    setNote(run.feedback?.note ?? "");
    setError("");
  }, [run.id, run.feedback?.rating, run.feedback?.note]);

  if (run.status !== "completed" && run.status !== "failed") {
    return null;
  }

  const submit = async (nextRating: 1 | -1 | null, nextNote: string) => {
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const updated =
        nextRating === null
          ? await api.clearRunFeedback(run.id)
          : await api.putRunFeedback(run.id, nextRating, nextNote);
      setRating(updated.feedback?.rating ?? null);
      setNote(updated.feedback?.note ?? "");
      onChange?.(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "تعذّر حفظ التقييم. حاول مرة أخرى.");
    } finally {
      setSaving(false);
    }
  };

  const chooseRating = (value: 1 | -1) => {
    if (saving) return;
    if (rating === value) {
      void submit(null, "");
      return;
    }
    void submit(value, note);
  };

  if (compact) {
    return (
      <span className="run-feedback is-compact" aria-label="تقييم جودة الإجابة">
        <button
          type="button"
          className={`feedback-icon-btn ${rating === 1 ? "is-up is-active" : ""}`}
          onClick={() => chooseRating(1)}
          disabled={saving}
          aria-label={rating === 1 ? "إلغاء تقييم الإجابة المفيدة" : "الإجابة مفيدة"}
          aria-pressed={rating === 1}
          title={rating === 1 ? "إلغاء التقييم الإيجابي" : "الإجابة مفيدة"}
        >
          {saving && rating === 1 ? <Loader2 size={13} className="spin" /> : <ThumbsUp size={14} />}
        </button>
        <button
          type="button"
          className={`feedback-icon-btn ${rating === -1 ? "is-down is-active" : ""}`}
          onClick={() => chooseRating(-1)}
          disabled={saving}
          aria-label={rating === -1 ? "إلغاء تقييم الإجابة غير المفيدة" : "الإجابة غير مفيدة"}
          aria-pressed={rating === -1}
          title={rating === -1 ? "إلغاء التقييم السلبي" : "الإجابة غير مفيدة"}
        >
          {saving && rating !== 1 ? <Loader2 size={13} className="spin" /> : <ThumbsDown size={14} />}
        </button>
        {error && (
          <span className="feedback-error" role="alert" title={error}>
            {error}
          </span>
        )}
      </span>
    );
  }

  return (
    <section className="run-feedback" aria-label="تقييم جودة الإجابة">
      <div className="run-feedback-head">
        <span className="run-feedback-title">تقييم جودة الإجابة</span>
        <span className="run-feedback-hint">
          {rating === 1 ? "شكراً لتقييمك الإيجابي" : rating === -1 ? "شكراً، سنستفيد من ملاحظتك" : "هل كانت الإجابة مفيدة؟"}
        </span>
      </div>
      <div className="run-feedback-actions">
        <button
          type="button"
          className={`feedback-btn ${rating === 1 ? "is-up is-active" : ""}`}
          onClick={() => chooseRating(1)}
          disabled={saving}
          aria-pressed={rating === 1}
        >
          <ThumbsUp size={15} />
          مفيدة
        </button>
        <button
          type="button"
          className={`feedback-btn ${rating === -1 ? "is-down is-active" : ""}`}
          onClick={() => chooseRating(-1)}
          disabled={saving}
          aria-pressed={rating === -1}
        >
          <ThumbsDown size={15} />
          غير مفيدة
        </button>
        {saving && <Loader2 size={15} className="spin feedback-spinner" />}
      </div>
      {showNote && (
        <div className="run-feedback-note">
          <input
            className="text-input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="ملاحظة اختيارية عن جودة الإجابة..."
            maxLength={500}
            disabled={saving}
            aria-label="ملاحظة تقييم الجودة"
          />
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => void submit(rating, note)}
            disabled={!rating || saving}
          >
            {saving ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
            حفظ الملاحظة
          </button>
        </div>
      )}
      {error && (
        <p className="feedback-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
