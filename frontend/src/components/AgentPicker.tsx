import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, ChevronDown, Crown, Plus, Settings2, Users } from "lucide-react";
import type { Agent, Provider, ToolInfo } from "../types";
import { toolTitle } from "../lib/format";
import { AgentAvatar } from "./AgentAvatar";

interface AgentPickerProps {
  agents: Agent[];
  selected: Agent | null;
  providers: Provider[];
  tools: ToolInfo[];
  onSelect: (agent: Agent) => void;
  onManage: () => void;
  multiMode: boolean;
  onToggleMultiMode: (enabled: boolean) => void;
  selectedMemberIds: string[];
  onToggleMember: (agentId: string) => void;
}

export function AgentPicker({
  agents,
  selected,
  providers,
  tools,
  onSelect,
  onManage,
  multiMode,
  onToggleMultiMode,
  selectedMemberIds,
  onToggleMember,
}: AgentPickerProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (!selected) {
    return (
      <button className="agent-picker-btn is-empty" onClick={onManage} type="button">
        <span>لا يوجد وكيل</span>
        <Settings2 size={15} />
      </button>
    );
  }

  const teamCount = 1 + selectedMemberIds.length;

  return (
    <div className="agent-picker" ref={rootRef}>
      <button
        type="button"
        className={`agent-picker-btn ${multiMode ? "is-multi" : ""}`}
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="listbox"
        aria-expanded={open}
        title={multiMode ? "الوكيل النشط هو منسّق الفريق — تبديل الوكيل أو الفريق" : "تبديل الوكيل"}
      >
        <AgentAvatar icon={selected.icon} color={selected.color} size={28} />
        <span className="agent-picker-name">{selected.name}</span>
        {multiMode && (
          <span className="agent-picker-multi" title="وضع تعدد الوكلاء">
            <Crown size={12} />
            <span>{teamCount}</span>
          </span>
        )}
        <ChevronDown size={15} className={open ? "is-rotated" : ""} />
      </button>

      {open && (
        <>
          <div className="popover-backdrop" onClick={() => setOpen(false)} aria-hidden="true" />
          <div
            className="agent-menu"
            role="dialog"
            aria-label="اختيار الوكيل وإعدادات تعدد الوكلاء"
          >
            <div className="agent-menu-head">
              <div className="agent-menu-head-text">
                <strong>{multiMode ? "تعدد الوكلاء" : "اختر الوكيل"}</strong>
                <small>
                  {multiMode
                    ? "الوكيل النشط يصبح المنسّق؛ اضغط على الوكلاء لإضافتهم للفريق."
                    : "لكل وكيل تعليماته وأدواته المصرّح بها"}
                </small>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={multiMode}
                className={`agent-mode-toggle ${multiMode ? "is-on" : ""}`}
                onClick={() => onToggleMultiMode(!multiMode)}
                title={multiMode ? "إيقاف وضع تعدد الوكلاء" : "تشغيل وضع تعدد الوكلاء"}
              >
                <Users size={13} />
                <span>تعدد الوكلاء</span>
                <span className="agent-mode-track" aria-hidden="true">
                  <span />
                </span>
              </button>
            </div>

            {multiMode && (
              <div className="agent-team-summary" aria-live="polite">
                <span className="agent-team-summary-role">
                  <Crown size={12} /> المنسّق: {selected.name}
                </span>
                <span className="agent-team-summary-count">
                  {selectedMemberIds.length === 0
                    ? "لم تختر وكلاء إضافيين"
                    : `${selectedMemberIds.length} ${
                        selectedMemberIds.length === 1
                          ? "وكيل مشارك"
                          : selectedMemberIds.length === 2
                            ? "وكيلان مشاركان"
                            : "وكلاء مشاركون"
                      }`}
                </span>
              </div>
            )}

            <div
              className="agent-menu-list"
              role="listbox"
              aria-label="اختر الوكيل"
              aria-multiselectable={multiMode || undefined}
            >
              {agents.map((agent) => {
                const active = agent.id === selected.id;
                const highlighted =
                  !active && multiMode && selectedMemberIds.includes(agent.id);
                const provider = providers.find((item) => item.id === agent.provider);
                return (
                  <div
                    key={agent.id}
                    className={`agent-option-row ${highlighted ? "is-highlighted" : ""}`}
                  >
                    <button
                      type="button"
                      role="option"
                      aria-selected={active || highlighted}
                      className={`agent-option ${active ? "is-active" : ""} ${
                        highlighted ? "is-highlighted" : ""
                      }`}
                      onClick={() => {
                        if (multiMode) {
                          if (!active) onToggleMember(agent.id);
                        } else {
                          onSelect(agent);
                          setOpen(false);
                        }
                      }}
                    >
                      <AgentAvatar icon={agent.icon} color={agent.color} size={38} />
                      <span className="agent-option-body">
                        <span className="agent-option-name">
                          <span className="agent-option-title">{agent.name}</span>
                          {active ? (
                            multiMode ? (
                              <span className="agent-role-badge is-orchestrator">
                                <Crown size={11} /> المنسّق
                              </span>
                            ) : (
                              <Check size={14} />
                            )
                          ) : multiMode ? (
                            <span
                              className={`agent-select-box ${highlighted ? "is-checked" : ""}`}
                              aria-hidden="true"
                            >
                              {highlighted ? <Check size={12} /> : <Plus size={12} />}
                            </span>
                          ) : null}
                        </span>
                        <span className="agent-option-desc">{agent.description || "وكيل عام"}</span>
                        <span className="agent-option-meta">
                          {provider?.title_ar ?? agent.provider} · {agent.tools.length} أدوات
                          {agent.tools.length > 0 &&
                            `: ${agent.tools
                              .slice(0, 2)
                              .map((name) => toolTitle(tools, name))
                              .join("، ")}`}
                        </span>
                      </span>
                    </button>
                    {multiMode && !active && (
                      <button
                        type="button"
                        className="agent-set-active-btn"
                        title="تعيينه وكيلاً نشطاً (منسّقاً)"
                        aria-label={`تعيين ${agent.name} وكيلاً نشطاً`}
                        onClick={() => {
                          onSelect(agent);
                          setOpen(false);
                        }}
                      >
                        <Crown size={14} />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            {multiMode && (
              <div className="agent-menu-hint">
                {selectedMemberIds.length === 0
                  ? "اختر وكيلاً واحداً على الأقل لتفعيل التنسيق الجماعي؛ بدون اختيار ستعمل المهمة على الوكيل النشط وحده."
                  : "عند الإرسال يوزّع الوكيل النشط المهام على الفريق ثم يجمع النتائج في إجابة نهائية."}
              </div>
            )}

            <button
              type="button"
              className="agent-menu-footer"
              onClick={() => {
                setOpen(false);
                onManage();
              }}
            >
              <Settings2 size={15} />
              إدارة الوكلاء وإنشاء وكيل جديد
              <ArrowLeft size={15} />
            </button>
          </div>
        </>
      )}
    </div>
  );
}
