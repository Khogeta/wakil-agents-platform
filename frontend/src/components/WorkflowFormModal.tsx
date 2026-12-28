import { useEffect, useState, type FormEvent } from "react";
import { Bot, Check, Crown, Loader2, Users, Workflow as WorkflowIcon, X } from "lucide-react";
import type { Agent, Workflow, WorkflowPayload } from "../types";
import { api, ApiError } from "../lib/api";
import { AgentAvatar } from "./AgentAvatar";

interface WorkflowFormModalProps {
  open: boolean;
  workflow: Workflow | null;
  agents: Agent[];
  onClose: () => void;
  onSaved: (workflow: Workflow, mode: "create" | "edit") => void | Promise<void>;
}

export function WorkflowFormModal({
  open,
  workflow,
  agents,
  onClose,
  onSaved,
}: WorkflowFormModalProps) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [supervisorId, setSupervisorId] = useState("");
  const [memberIds, setMemberIds] = useState<string[]>([]);
  const [maxSubtasks, setMaxSubtasks] = useState(4);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setError("");
    if (workflow) {
      setName(workflow.name);
      setDescription(workflow.description);
      setSupervisorId(workflow.supervisor_id);
      setMemberIds(workflow.member_ids);
      setMaxSubtasks(workflow.max_subtasks);
      return;
    }
    const first = agents[0];
    const firstSupervisorId = first?.id ?? "";
    setName("");
    setDescription("");
    setSupervisorId(firstSupervisorId);
    setMemberIds(
      agents
        .filter((agent) => agent.id !== firstSupervisorId)
        .slice(0, 2)
        .map((agent) => agent.id),
    );
    setMaxSubtasks(4);
  }, [open, workflow, agents]);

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

  const availableMembers = agents.filter((agent) => agent.id !== supervisorId);
  const supervisor = agents.find((agent) => agent.id === supervisorId) ?? null;
  const isEdit = Boolean(workflow);

  const changeSupervisor = (nextId: string) => {
    setSupervisorId(nextId);
    setMemberIds((previous) => {
      const cleaned = previous.filter((id) => id !== nextId);
      if (cleaned.length > 0) return cleaned;
      const fallback = agents.find((agent) => agent.id !== nextId);
      return fallback ? [fallback.id] : [];
    });
  };

  const toggleMember = (agentId: string) => {
    setMemberIds((previous) =>
      previous.includes(agentId)
        ? previous.filter((id) => id !== agentId)
        : [...previous, agentId],
    );
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving) return;
    setError("");
    if (name.trim().length < 2) {
      setError("اسم التدفق مطلوب (حرفان على الأقل).");
      return;
    }
    if (!supervisorId) {
      setError("اختر وكيل المشرف أولاً.");
      return;
    }
    if (memberIds.length === 0) {
      setError("اختر وكيلاً واحداً على الأقل ضمن فريق التنفيذ.");
      return;
    }
    const payload: WorkflowPayload = {
      name: name.trim(),
      description: description.trim(),
      supervisor_id: supervisorId,
      member_ids: memberIds,
      max_subtasks: maxSubtasks,
    };
    setSaving(true);
    try {
      const saved = workflow
        ? await api.updateWorkflow(workflow.id, payload)
        : await api.createWorkflow(payload);
      await onSaved(saved, isEdit ? "edit" : "create");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "تعذّر حفظ التدفق. حاول مرة أخرى.",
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
        className="modal agent-modal workflow-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="workflow-modal-title"
      >
        <div className="modal-head">
          <div className="modal-head-title">
            <span className="modal-icon workflow-modal-icon">
              <WorkflowIcon size={20} />
            </span>
            <div>
              <h2 id="workflow-modal-title">
                {isEdit ? "تعديل التدفق متعدد الوكلاء" : "إنشاء تدفق متعدد الوكلاء"}
              </h2>
              <p>
                اختر وكيل مشرفاً يوزّع المهام، وفريقاً ينفّذها ثم يجمع المشرف النتائج في إجابة واحدة.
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
                  <h3>هوية التدفق</h3>
                  <p>اسم واضح ووصف موجز يوضّح متى تستخدم هذا الفريق.</p>
                </div>
              </div>
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="workflow-name">اسم التدفق</label>
                  <input
                    id="workflow-name"
                    className="text-input"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="مثال: فريق التحليل والتقرير"
                    maxLength={60}
                    autoFocus
                  />
                  <span className="field-hint">{name.length}/60</span>
                </div>
                <div className="field">
                  <label htmlFor="workflow-max-subtasks">الحد الأقصى للمهام الفرعية</label>
                  <select
                    id="workflow-max-subtasks"
                    className="select-input"
                    value={maxSubtasks}
                    onChange={(event) => setMaxSubtasks(Number(event.target.value))}
                  >
                    {[1, 2, 3, 4, 5, 6].map((value) => (
                      <option key={value} value={value}>
                        {value} {value === 1 ? "مهمة" : "مهام"}
                      </option>
                    ))}
                  </select>
                  <span className="field-hint">يمنع تجاوز هذا العدد عند توزيع المشرف للمهام.</span>
                </div>
              </div>
              <div className="field workflow-desc-field">
                <label htmlFor="workflow-desc">الوصف (اختياري)</label>
                <textarea
                  id="workflow-desc"
                  className="text-area workflow-desc-area"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="ماذا ينجز هذا الفريق؟ وما نوع المهام المناسبة له؟"
                  maxLength={240}
                />
                <span className="field-hint">{description.length}/240</span>
              </div>
            </section>

            <section className="form-section">
              <div className="form-section-head">
                <span className="form-step">2</span>
                <div>
                  <h3>وكيل المشرف</h3>
                  <p>يخطّط المهام ويوزّعها على الفريق ثم يصوغ الإجابة النهائية المنسّقة.</p>
                </div>
              </div>
              <div className="field">
                <label htmlFor="workflow-supervisor">
                  <Crown size={13} /> اختر المشرف
                </label>
                <select
                  id="workflow-supervisor"
                  className="select-input"
                  value={supervisorId}
                  onChange={(event) => changeSupervisor(event.target.value)}
                >
                  {agents.length === 0 && <option value="">لا يوجد وكلاء متاحون</option>}
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}
                    </option>
                  ))}
                </select>
              </div>
              {supervisor && (
                <div className="workflow-supervisor-preview">
                  <AgentAvatar icon={supervisor.icon} color={supervisor.color} size={38} />
                  <div>
                    <strong>{supervisor.name}</strong>
                    <p>{supervisor.description || "لم يُضف وصف لهذا الوكيل."}</p>
                  </div>
                </div>
              )}
            </section>

            <section className="form-section">
              <div className="form-section-head">
                <span className="form-step">3</span>
                <div>
                  <h3>فريق التنفيذ</h3>
                  <p>اختر وكيلاً واحداً على الأقل. لا يمكن ضم المشرف إلى فريق التنفيذ.</p>
                </div>
              </div>
              {availableMembers.length === 0 ? (
                <p className="workflow-no-members">
                  <Bot size={15} />
                  تحتاج إلى وكيلين على الأقل في مساحة العمل: واحد كمشرف وآخر ضمن فريق التنفيذ.
                </p>
              ) : (
                <div className="member-pick-grid">
                  {availableMembers.map((agent) => {
                    const selected = memberIds.includes(agent.id);
                    const toolsCount = agent.tools.length;
                    return (
                      <button
                        key={agent.id}
                        type="button"
                        className={`member-pick ${selected ? "is-selected" : ""}`}
                        onClick={() => toggleMember(agent.id)}
                        aria-pressed={selected}
                      >
                        <AgentAvatar icon={agent.icon} color={agent.color} size={36} />
                        <span className="member-pick-text">
                          <strong>{agent.name}</strong>
                          <small>
                            {toolsCount > 0 ? `${toolsCount} أدوات مفعّلة` : "بلا أدوات مفعّلة"}
                          </small>
                        </span>
                        <span className="member-pick-check" aria-hidden="true">
                          {selected ? <Check size={14} /> : <Users size={13} />}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
              <span className="field-hint workflow-member-count">
                {memberIds.length} من {availableMembers.length} وكلاء مختارين للتنفيذ
              </span>
            </section>
          </div>

          <div className="modal-foot">
            <span className="field-hint workflow-foot-hint">
              تُحفظ نقطة استئناف بعد كل مهمة فرعية، ويمكن إكمال التدفق لاحقاً دون إعادة المهام المكتملة.
            </span>
            <div className="modal-actions">
              <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
                إلغاء
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={saving || agents.length < 2}
              >
                {saving ? <Loader2 size={16} className="spin" /> : <WorkflowIcon size={16} />}
                {isEdit ? "حفظ التعديلات" : "إنشاء التدفق"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
