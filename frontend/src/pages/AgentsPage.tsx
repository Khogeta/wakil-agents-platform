import { useEffect, useState, type CSSProperties } from "react";
import {
  AlertTriangle,
  Bot,
  Brain,
  Cpu,
  ListChecks,
  Loader2,
  Pencil,
  Play,
  Plus,
  Puzzle,
  RefreshCw,
  Trash2,
  Wrench,
} from "lucide-react";
import type { Agent, Provider, SkillInfo, ToolInfo } from "../types";
import { api, ApiError } from "../lib/api";
import {
  agentColorVars,
  formatNumber,
  providerEnvironment,
  providerTitle,
  toolTitle,
} from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";
import { AgentFormModal } from "../components/AgentFormModal";
import { MarkdownContent } from "../components/MarkdownContent";

interface AgentsPageProps {
  agents: Agent[];
  providers: Provider[];
  tools: ToolInfo[];
  skills: SkillInfo[];
  onRefresh: () => Promise<void>;
  onOpenChat: (agent: Agent) => void;
  onManageProviders: () => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

export function AgentsPage({
  agents,
  providers,
  tools,
  skills,
  onRefresh,
  onOpenChat,
  onManageProviders,
  notify,
}: AgentsPageProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editingAgent, setEditingAgent] = useState<Agent | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Agent | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    void onRefresh();
  }, [onRefresh]);

  useEffect(() => {
    if (!deleteTarget) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !deleting) setDeleteTarget(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [deleteTarget, deleting]);

  const refresh = async () => {
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  };

  const openCreate = () => {
    setEditingAgent(null);
    setModalOpen(true);
  };

  const openEdit = (agent: Agent) => {
    setEditingAgent(agent);
    setModalOpen(true);
  };

  const handleSaved = async (agent: Agent, mode: "create" | "edit") => {
    setModalOpen(false);
    setEditingAgent(null);
    await onRefresh();
    notify(
      mode === "create"
        ? `تم إنشاء الوكيل «${agent.name}» وأصبح جاهزاً للتشغيل.`
        : `تم حفظ تعديلات الوكيل «${agent.name}».`,
      "success",
    );
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError("");
    try {
      const result = await api.deleteAgent(deleteTarget.id);
      const name = deleteTarget.name;
      setDeleteTarget(null);
      await onRefresh();
      notify(result.message || `تم حذف الوكيل «${name}».`, "info");
    } catch (error) {
      setDeleteError(error instanceof ApiError ? error.message : "تعذّر حذف الوكيل. حاول مرة أخرى.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">الإدارة</span>
            <h1>الوكلاء</h1>
            <p>أنشئ وكلاء متخصصين واضبط تعليماتهم ونماذجهم وأدواتهم.</p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-ghost" onClick={() => void refresh()} disabled={refreshing}>
              <RefreshCw size={16} className={refreshing ? "spin" : ""} />
              تحديث
            </button>
            <button type="button" className="btn btn-primary" onClick={openCreate}>
              <Plus size={17} />
              وكيل جديد
            </button>
          </div>
        </header>

        <div className="agents-summary">
          <span className="summary-chip">
            <Bot size={15} /> {formatNumber(agents.length)} وكلاء
          </span>
          <span className="summary-chip">
            <Wrench size={15} /> {formatNumber(tools.length)} أدوات مسجّلة
          </span>
          <span className="summary-chip">
            <Puzzle size={15} /> {formatNumber(skills.length)} مهارات في المكتبة
          </span>
        </div>

        {agents.length === 0 ? (
          <div className="empty-panel">
            <span className="empty-panel-icon">
              <Bot size={30} />
            </span>
            <h2>لا يوجد وكلاء في مساحة العمل بعد</h2>
            <p>أنشئ وكيلاً وحدّد تعليماته ونموذجه وأدواته، أو ابدأ من قالب جاهز.</p>
            <button type="button" className="btn btn-primary" onClick={openCreate}>
              <Plus size={17} />
              إنشاء أول وكيل
            </button>
          </div>
        ) : (
          <div className="agents-grid">
            {agents.map((agent) => {
              const palette = agentColorVars(agent.color);
              const provider = providers.find((item) => item.id === agent.provider);
              const ready = Boolean(provider?.configured);
              const style = {
                "--agent-color": palette.color,
                "--agent-soft": palette.soft,
              } as CSSProperties;
              return (
                <article key={agent.id} className="agent-card" style={style}>
                  <div className="agent-card-top">
                    <AgentAvatar icon={agent.icon} color={agent.color} size={50} />
                    <div className="agent-card-title">
                      <h2>{agent.name}</h2>
                      <span className="agent-card-sub">
                        {formatNumber(agent.runs_count)} تنفيذ مسجّل
                      </span>
                    </div>
                    <span className={`ready-pill ${ready ? "is-ready" : "is-warn"}`}>
                      <i />
                      {ready ? "جاهز" : "يحتاج مفتاحاً"}
                    </span>
                  </div>

                  <p className="agent-desc">{agent.description || "لم يُضف وصف لهذا الوكيل بعد."}</p>

                  <div className="agent-model-row">
                    <span className="model-tag" title={provider?.description_ar}>
                      <Cpu size={14} />
                      {providerTitle(providers, agent.provider)}
                      {provider && <em>{providerEnvironment(provider)}</em>}
                    </span>
                    <code dir="ltr" title="اسم النموذج اللغوي">
                      {agent.model}
                    </code>
                  </div>

                  <div className="agent-tools-row">
                    <span className="agent-row-label">
                      <Wrench size={14} /> الأدوات المصرّح بها
                    </span>
                    <div className="agent-chip-list">
                      {(agent.tools ?? []).length === 0 ? (
                        <span className="no-tools-chip">لا أدوات مفعّلة</span>
                      ) : (
                        agent.tools.map((name) => (
                          <span key={name} className="agent-tool-chip">
                            {toolTitle(tools, name)}
                          </span>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="agent-tools-row">
                    <span className="agent-row-label">
                      <Puzzle size={14} /> المهارات المركّبة
                    </span>
                    <div className="agent-chip-list">
                      {(agent.skills ?? []).length === 0 ? (
                        <span className="no-tools-chip">لا مهارات مركّبة</span>
                      ) : (
                        agent.skills.map((skillId) => {
                          const skill = skills.find((item) => item.id === skillId);
                          return (
                            <span
                              key={skillId}
                              className="agent-skill-chip"
                              title={skill?.description ?? `المهارة «${skillId}» غير موجودة حالياً في المكتبة.`}
                            >
                              <Puzzle size={11} />
                              {skill?.name ?? skillId}
                            </span>
                          );
                        })
                      )}
                    </div>
                  </div>

                  <div className="agent-config-row">
                    <div className="agent-config-item">
                      <ListChecks size={15} />
                      <span>
                        <small>الحد الأقصى للخطوات</small>
                        <strong>
                          {agent.unlimited_steps
                            ? "بلا حد (حسب سياق النموذج)"
                            : `${formatNumber(agent.max_steps)} خطوات`}
                        </strong>
                      </span>
                    </div>
                    <div className="agent-config-item">
                      <Brain size={15} />
                      <span>
                        <small>ذاكرة المحادثة</small>
                        <strong>
                          {agent.memory_enabled
                            ? agent.unlimited_memory
                              ? "بلا حد (كل المهام السابقة)"
                              : `آخر ${formatNumber(agent.memory_window)} مهام`
                            : "معطّلة"}
                        </strong>
                      </span>
                    </div>
                  </div>

                  <details className="agent-instructions">
                    <summary>
                      {agent.instructions.trim()
                        ? "عرض تعليمات النظام"
                        : "عرض التوجيه العام"}
                    </summary>
                    {agent.instructions.trim() ? (
                      <MarkdownContent content={agent.instructions} />
                    ) : (
                      <p className="agent-instructions-fallback">
                        لا توجد تعليمات مخصصة لهذا الوكيل؛ يستخدم التوجيه العام العربي المدمج في
                        منصة «وكيل» للدعم والمهام العامة.
                      </p>
                    )}
                  </details>

                  <div className="agent-card-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-small"
                      onClick={() => onOpenChat(agent)}
                    >
                      <Play size={15} />
                      تشغيل الوكيل
                    </button>
                    <button type="button" className="btn btn-ghost btn-small" onClick={() => openEdit(agent)}>
                      <Pencil size={15} />
                      تعديل
                    </button>
                    <button
                      type="button"
                      className="icon-btn danger-hover"
                      onClick={() => {
                        setDeleteError("");
                        setDeleteTarget(agent);
                      }}
                      aria-label={`حذف الوكيل ${agent.name}`}
                      title="حذف الوكيل"
                    >
                      <Trash2 size={17} />
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      <AgentFormModal
        open={modalOpen}
        agent={editingAgent}
        providers={providers}
        tools={tools}
        skills={skills}
        onClose={() => {
          setModalOpen(false);
          setEditingAgent(null);
        }}
        onSaved={(agent, mode) => void handleSaved(agent, mode)}
        onManageProviders={onManageProviders}
      />

      {deleteTarget && (
        <div
          className="modal-overlay"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !deleting) setDeleteTarget(null);
          }}
        >
          <div className="modal confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="delete-title">
            <div className="confirm-icon">
              <AlertTriangle size={24} />
            </div>
            <h2 id="delete-title">حذف الوكيل «{deleteTarget.name}»؟</h2>
            <p>سيُحذف الوكيل نهائياً مع إعداداته، ويبقى سجل تنفيذاته محفوظاً.</p>
            {deleteError && (
              <p className="form-error" role="alert">
                {deleteError}
              </p>
            )}
            <div className="confirm-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setDeleteTarget(null)}
                disabled={deleting}
              >
                إلغاء
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void confirmDelete()}
                disabled={deleting}
              >
                {deleting && <Loader2 size={16} className="spin" />}
                حذف الوكيل
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
