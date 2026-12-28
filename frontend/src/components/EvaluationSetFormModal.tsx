import { useEffect, useState, type FormEvent } from "react";
import {
  Bot,
  FlaskConical,
  Loader2,
  Plus,
  Trash2,
  Workflow as WorkflowIcon,
  X,
} from "lucide-react";
import type {
  Agent,
  EvaluationSet,
  EvaluationSetPayload,
  EvaluationTargetType,
  Workflow,
} from "../types";
import { api, ApiError } from "../lib/api";

interface CaseDraft {
  key: string;
  id?: string;
  task: string;
  keywordsText: string;
}

interface EvaluationSetFormModalProps {
  open: boolean;
  evaluationSet: EvaluationSet | null;
  workflows: Workflow[];
  agents: Agent[];
  onClose: () => void;
  onSaved: (item: EvaluationSet, mode: "create" | "edit") => void | Promise<void>;
}

let draftCounter = 0;
function nextKey(): string {
  draftCounter += 1;
  return `draft-${Date.now()}-${draftCounter}`;
}

function parseKeywords(raw: string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const part of raw.split(/[،,\n]+/)) {
    const value = part.trim();
    if (value && !seen.has(value)) {
      seen.add(value);
      result.push(value);
    }
  }
  return result;
}

export function EvaluationSetFormModal({
  open,
  evaluationSet,
  workflows,
  agents,
  onClose,
  onSaved,
}: EvaluationSetFormModalProps) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [targetType, setTargetType] = useState<EvaluationTargetType>("workflow");
  const [targetId, setTargetId] = useState("");
  const [cases, setCases] = useState<CaseDraft[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setError("");
    if (evaluationSet) {
      setName(evaluationSet.name);
      setDescription(evaluationSet.description);
      setTargetType(evaluationSet.target_type);
      setTargetId(evaluationSet.target_id);
      setCases(
        evaluationSet.cases.map((item) => ({
          key: item.id,
          id: item.id,
          task: item.task,
          keywordsText: item.expected_keywords.join("، "),
        })),
      );
      return;
    }
    setName("");
    setDescription("");
    setTargetType("workflow");
    setTargetId(workflows[0]?.id ?? agents[0]?.id ?? "");
    setCases([{ key: nextKey(), task: "", keywordsText: "" }]);
  }, [open, evaluationSet, workflows, agents]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !saving) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.body.classList.add("modal-open");
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.classList.remove("modal-open");
    };
  }, [open, saving, onClose]);

  if (!open) return null;

  const isEdit = Boolean(evaluationSet);
  const targetOptions =
    targetType === "workflow"
      ? workflows.map((item) => ({ id: item.id, name: item.name }))
      : agents.map((item) => ({ id: item.id, name: item.name }));

  const changeTargetType = (next: EvaluationTargetType) => {
    setTargetType(next);
    const firstId =
      next === "workflow" ? workflows[0]?.id ?? "" : agents[0]?.id ?? "";
    setTargetId(firstId);
  };

  const updateCase = (key: string, patch: Partial<CaseDraft>) => {
    setCases((previous) =>
      previous.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
  };

  const addCase = () => {
    if (cases.length >= 20) {
      setError("الحد الأقصى لحالات الاختبار في المجموعة الواحدة هو 20 حالة.");
      return;
    }
    setError("");
    setCases((previous) => [...previous, { key: nextKey(), task: "", keywordsText: "" }]);
  };

  const removeCase = (key: string) => {
    setCases((previous) => (previous.length <= 1 ? previous : previous.filter((item) => item.key !== key)));
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving) return;
    setError("");
    if (name.trim().length < 2) {
      setError("اسم مجموعة التقييم مطلوب (حرفان على الأقل).");
      return;
    }
    if (!targetId) {
      setError(
        targetType === "workflow"
          ? "اختر التدفق المستهدف. أنشئ تدفقاً أولاً إن لم يكن لديك أي تدفق."
          : "اختر الوكيل المستهدف.",
      );
      return;
    }
    if (cases.length === 0) {
      setError("أضف حالة اختبار واحدة على الأقل.");
      return;
    }
    const normalizedCases = [];
    for (let index = 0; index < cases.length; index += 1) {
      const item = cases[index];
      if (!item.task.trim()) {
        setError(`نص الحالة رقم ${index + 1} مطلوب.`);
        return;
      }
      const keywords = parseKeywords(item.keywordsText);
      if (keywords.length > 12) {
        setError(`الحالة رقم ${index + 1} تحتوي على أكثر من 12 كلمة مفتاحية.`);
        return;
      }
      normalizedCases.push({
        ...(item.id ? { id: item.id } : {}),
        task: item.task.trim(),
        expected_keywords: keywords,
      });
    }
    const payload: EvaluationSetPayload = {
      name: name.trim(),
      description: description.trim(),
      target_type: targetType,
      target_id: targetId,
      cases: normalizedCases,
    };
    setSaving(true);
    try {
      const saved = evaluationSet
        ? await api.updateEvaluationSet(evaluationSet.id, payload)
        : await api.createEvaluationSet(payload);
      await onSaved(saved, isEdit ? "edit" : "create");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "تعذّر حفظ مجموعة التقييم. حاول مرة أخرى.",
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="modal-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div
        className="modal agent-modal eval-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="eval-modal-title"
      >
        <div className="modal-head">
          <div className="modal-head-title">
            <span className="modal-icon eval-modal-icon">
              <FlaskConical size={20} />
            </span>
            <div>
              <h2 id="eval-modal-title">
                {isEdit ? "تعديل مجموعة التقييم" : "إنشاء مجموعة تقييم واختبارات انحدار"}
              </h2>
              <p>
                حالات اختبار بكلمات مفتاحية متوقعة؛ تشغيل المجموعة يقارن النتائج بخط الأساس ويكشف
                الانحدار.
              </p>
            </div>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            disabled={saving}
            aria-label="إغلاق النافذة"
          >
            <X size={19} />
          </button>
        </div>

        <form className="workflow-form" onSubmit={(event) => void submit(event)}>
          <div className="modal-body">
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}

            <section className="form-section">
              <div className="form-section-head">
                <span className="form-step">1</span>
                <div>
                  <h3>هوية المجموعة</h3>
                  <p>اسم ووصف مختصران يوضّحان ما تختبره هذه المجموعة.</p>
                </div>
              </div>
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="eval-name">اسم المجموعة</label>
                  <input
                    id="eval-name"
                    className="text-input"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="مثال: فحص دقة الإجابات الأساسية"
                    maxLength={80}
                    autoFocus
                  />
                  <span className="field-hint">{name.length}/80</span>
                </div>
                <div className="field">
                  <label htmlFor="eval-desc">الوصف (اختياري)</label>
                  <input
                    id="eval-desc"
                    className="text-input"
                    value={description}
                    onChange={(event) => setDescription(event.target.value)}
                    placeholder="ما الذي تغطّيه هذه الاختبارات؟"
                    maxLength={300}
                  />
                  <span className="field-hint">{description.length}/300</span>
                </div>
              </div>
            </section>

            <section className="form-section">
              <div className="form-section-head">
                <span className="form-step">2</span>
                <div>
                  <h3>الهدف المُقيَّم</h3>
                  <p>يمكن تقييم وكيل واحد أو تدفق متعدد الوكلاء كاملاً.</p>
                </div>
              </div>
              <div className="eval-target-toggle" role="group" aria-label="نوع الهدف">
                <button
                  type="button"
                  className={`eval-target-btn ${targetType === "workflow" ? "is-active" : ""}`}
                  onClick={() => changeTargetType("workflow")}
                  aria-pressed={targetType === "workflow"}
                >
                  <WorkflowIcon size={16} />
                  تدفق متعدد الوكلاء
                </button>
                <button
                  type="button"
                  className={`eval-target-btn ${targetType === "agent" ? "is-active" : ""}`}
                  onClick={() => changeTargetType("agent")}
                  aria-pressed={targetType === "agent"}
                >
                  <Bot size={16} />
                  وكيل واحد
                </button>
              </div>
              <div className="field eval-target-field">
                <label htmlFor="eval-target">
                  {targetType === "workflow" ? "التدفق المستهدف" : "الوكيل المستهدف"}
                </label>
                <select
                  id="eval-target"
                  className="select-input"
                  value={targetId}
                  onChange={(event) => setTargetId(event.target.value)}
                  disabled={targetOptions.length === 0}
                >
                  {targetOptions.length === 0 && (
                    <option value="">
                      {targetType === "workflow"
                        ? "لا توجد تدفقات بعد؛ أنشئ تدفقاً أولاً"
                        : "لا يوجد وكلاء بعد"}
                    </option>
                  )}
                  {targetOptions.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.name}
                    </option>
                  ))}
                </select>
                <span className="field-hint">
                  {targetType === "workflow"
                    ? "سيُشغَّل التدفق كاملاً لكل حالة اختبار ويُحتسب زمنه ورموزه ضمن النتيجة."
                    : "سيُشغَّل الوكيل مباشرة لكل حالة اختبار."}
                </span>
              </div>
            </section>

            <section className="form-section">
              <div className="form-section-head eval-cases-head">
                <span className="form-step">3</span>
                <div>
                  <h3>حالات الاختبار</h3>
                  <p>
                    لكل حالة مهمة وكلمات مفتاحية متوقعة في الإجابة. تمر الحالة إذا ظهرت جميع
                    الكلمات المفتاحية وكان التنفيذ مكتملاً.
                  </p>
                </div>
                <span className="eval-case-count">{cases.length}/20</span>
              </div>

              <div className="eval-case-editor-list">
                {cases.map((item, index) => (
                  <div key={item.key} className="eval-case-editor">
                    <div className="eval-case-editor-head">
                      <span className="eval-case-number">الحالة {index + 1}</span>
                      <button
                        type="button"
                        className="icon-btn eval-case-remove"
                        onClick={() => removeCase(item.key)}
                        disabled={cases.length <= 1 || saving}
                        aria-label={`حذف الحالة ${index + 1}`}
                        title="حذف الحالة"
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                    <div className="field">
                      <label htmlFor={`eval-case-task-${item.key}`}>نص المهمة</label>
                      <textarea
                        id={`eval-case-task-${item.key}`}
                        className="text-area eval-case-task"
                        value={item.task}
                        onChange={(event) => updateCase(item.key, { task: event.target.value })}
                        placeholder="مثال: ما الحد الأقصى لأيام الإجازة السنوية التي يمكن ترحيلها إلى السنة التالية؟"
                        maxLength={2000}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor={`eval-case-keywords-${item.key}`}>
                        الكلمات المفتاحية المتوقعة (اختياري)
                      </label>
                      <input
                        id={`eval-case-keywords-${item.key}`}
                        className="text-input"
                        value={item.keywordsText}
                        onChange={(event) =>
                          updateCase(item.key, { keywordsText: event.target.value })
                        }
                        placeholder="مثال: 5 أيام، ترحيل"
                      />
                      <span className="field-hint eval-keyword-hint">
                        افصل بين الكلمات بفاصلة. اتركها فارغة إذا كان يكفي اكتمال التنفيذ دون نص
                        محدد.
                      </span>
                    </div>
                    {parseKeywords(item.keywordsText).length > 0 && (
                      <div className="eval-keyword-preview">
                        {parseKeywords(item.keywordsText).map((keyword) => (
                          <span key={keyword} className="keyword-chip">
                            {keyword}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <button
                type="button"
                className="btn btn-ghost btn-small eval-add-case"
                onClick={addCase}
                disabled={cases.length >= 20 || saving}
              >
                <Plus size={15} /> إضافة حالة اختبار
              </button>
            </section>
          </div>

          <div className="modal-foot">
            <span className="field-hint workflow-foot-hint">
              أول تشغيل يصبح خط أساس تلقائياً، ويمكنك تعيين أي تشغيل لاحق كخط أساس جديد.
            </span>
            <div className="modal-actions">
              <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
                إلغاء
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={saving || targetOptions.length === 0}
              >
                {saving ? <Loader2 size={16} className="spin" /> : <FlaskConical size={16} />}
                {isEdit ? "حفظ التعديلات" : "إنشاء المجموعة"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
