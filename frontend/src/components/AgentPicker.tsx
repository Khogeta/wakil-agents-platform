import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, ChevronDown, Settings2 } from "lucide-react";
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
}

export function AgentPicker({ agents, selected, providers, tools, onSelect, onManage }: AgentPickerProps) {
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

  return (
    <div className="agent-picker" ref={rootRef}>
      <button
        type="button"
        className="agent-picker-btn"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="listbox"
        aria-expanded={open}
        title="تبديل الوكيل"
      >
        <AgentAvatar icon={selected.icon} color={selected.color} size={28} />
        <span className="agent-picker-name">{selected.name}</span>
        <ChevronDown size={15} className={open ? "is-rotated" : ""} />
      </button>

      {open && (
        <>
          <div className="popover-backdrop" onClick={() => setOpen(false)} aria-hidden="true" />
          <div className="agent-menu" role="listbox" aria-label="اختر الوكيل">
            <div className="agent-menu-head">
              <strong>اختر الوكيل</strong>
              <small>لكل وكيل تعليماته وأدواته المصرّح بها</small>
            </div>
            <div className="agent-menu-list">
              {agents.map((agent) => {
                const active = agent.id === selected.id;
                const provider = providers.find((item) => item.id === agent.provider);
                return (
                  <button
                    key={agent.id}
                    type="button"
                    role="option"
                    aria-selected={active}
                    className={`agent-option ${active ? "is-active" : ""}`}
                    onClick={() => {
                      onSelect(agent);
                      setOpen(false);
                    }}
                  >
                    <AgentAvatar icon={agent.icon} color={agent.color} size={38} />
                    <span className="agent-option-body">
                      <span className="agent-option-name">
                        {agent.name}
                        {active && <Check size={14} />}
                      </span>
                      <span className="agent-option-desc">{agent.description || "وكيل عام"}</span>
                      <span className="agent-option-meta">
                        {provider?.title_ar ?? agent.provider} · {agent.tools.length} أدوات
                        {agent.tools.length > 0 && `: ${agent.tools.slice(0, 2).map((name) => toolTitle(tools, name)).join("، ")}`}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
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
