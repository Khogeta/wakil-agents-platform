import {
  Bot,
  ChevronLeft,
  History,
  Layers3,
  MessageSquareText,
  Plug,
  Plus,
  PlugZap,
  Puzzle,
  Wrench,
  X,
} from "lucide-react";
import type { Agent, RouteName, RouteState, Run, Stats } from "../types";
import { relativeTime, statusLabel, truncate } from "../lib/format";
import { BrandMark } from "./BrandMark";

interface SidebarProps {
  route: RouteState;
  agents: Agent[];
  stats: Stats | null;
  recentRuns: Run[];
  skillCount: number;
  providerReadyCount: number;
  toolCount: number;
  integrationCount: number;
  open: boolean;
  onClose: () => void;
  onNavigate: (name: RouteName) => void;
  onOpenRun: (runId: number) => void;
  onNewChat: () => void;
}

const NAV_ITEMS: { name: RouteName; label: string; icon: typeof Bot; hint: string }[] = [
  { name: "chat", label: "المحادثة", icon: MessageSquareText, hint: "شغّل الوكلاء وتحدّث معهم" },
  { name: "agents", label: "الوكلاء", icon: Bot, hint: "أنشئ الوكلاء وعدّل إعداداتهم" },
  { name: "skills", label: "المهارات", icon: Puzzle, hint: "استعرض مكتبة المهارات واركبها على الوكلاء" },
  { name: "integrations", label: "التكاملات", icon: Plug, hint: "اربط أدوات خارجية عبر MCP و REST مع موافقة بشرية للعمليات الحساسة" },
  { name: "history", label: "سجل التنفيذ", icon: History, hint: "تتبّع الأثر والأداء والتكلفة" },
  { name: "tools", label: "الأدوات", icon: Wrench, hint: "استعرض سجل الأدوات وصلاحياتها" },
  { name: "providers", label: "المزوّدون", icon: PlugZap, hint: "أدخل مفاتيح API واضبط نماذج Ollama وLM Studio المحلية" },
];

export function Sidebar({
  route,
  agents,
  stats,
  recentRuns,
  skillCount,
  providerReadyCount,
  toolCount,
  integrationCount,
  open,
  onClose,
  onNavigate,
  onOpenRun,
  onNewChat,
}: SidebarProps) {
  const go = (name: RouteName) => {
    onNavigate(name);
    onClose();
  };

  return (
    <aside className={`sidebar ${open ? "is-open" : ""}`} aria-label="التنقل الرئيسي">
      <div className="sidebar-head">
        <button className="brand-button" onClick={() => go("chat")} aria-label="العودة إلى المحادثة">
          <BrandMark size="md" />
          <span className="brand-text">
            <strong>وكيل</strong>
            <small>منصة الوكلاء العرب</small>
          </span>
        </button>
        <button className="icon-btn sidebar-close" onClick={onClose} aria-label="إغلاق القائمة">
          <X size={18} />
        </button>
      </div>

      <button className="new-chat-btn" onClick={onNewChat}>
        <Plus size={18} />
        <span>محادثة جديدة</span>
      </button>

      <nav className="sidebar-nav" aria-label="أقسام المنصة">
        <span className="sidebar-label">المساحة</span>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = route.name === item.name;
          const count =
            item.name === "agents"
              ? agents.length
              : item.name === "history"
                ? stats?.runs_count ?? 0
                : item.name === "skills"
                  ? skillCount
                  : item.name === "tools"
                    ? toolCount
                    : item.name === "integrations"
                      ? integrationCount
                      : item.name === "providers"
                        ? providerReadyCount
                        : null;
          return (
            <button
              key={item.name}
              className={`nav-item ${active ? "is-active" : ""}`}
              onClick={() => go(item.name)}
              title={item.hint}
              aria-current={active ? "page" : undefined}
            >
              <Icon size={18} />
              <span className="nav-item-label">{item.label}</span>
              {count !== null && count > 0 && <span className="nav-count">{count}</span>}
            </button>
          );
        })}
      </nav>

      <div className="sidebar-recent">
        <div className="sidebar-section-head">
          <span className="sidebar-label">آخر المهام</span>
          {recentRuns.length > 0 && (
            <button className="sidebar-link" onClick={() => go("history")}>
              الكل
              <ChevronLeft size={13} />
            </button>
          )}
        </div>
        {recentRuns.length === 0 ? (
          <p className="recent-empty">لا توجد مهام بعد. ابدأ محادثة جديدة لتظهر هنا.</p>
        ) : (
          <ul className="recent-list">
            {recentRuns.slice(0, 5).map((run) => (
              <li key={run.id}>
                <button
                  className="recent-run"
                  onClick={() => {
                    onOpenRun(run.id);
                    onClose();
                  }}
                  title={run.task}
                >
                  <span className={`status-dot status-dot-${run.status}`} aria-hidden="true" />
                  <span className="recent-run-text">
                    <span className="recent-run-title">{truncate(run.task, 36)}</span>
                    <span className="recent-run-meta">
                      {run.agent_name} · {statusLabel(run.status)} · {relativeTime(run.created_at)}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="sidebar-footer">
        <div className="phase-card">
          <div className="phase-card-head">
            <span className="phase-icon">
              <Layers3 size={16} />
            </span>
            <div>
              <strong>المراحل الثلاث الأولى مفعّلة</strong>
              <small>المحرّك والمهارات وتكاملات MCP و REST بموافقة بشرية</small>
            </div>
          </div>
          <p>
            محرّك تنفيذ مبني على <bdi>LangGraph</bdi> (محرّك تدفّق عمل الوكلاء)، وأدوات أصلية
            وأدوات خارجية عبر <bdi>MCP</bdi> و<bdi>REST</bdi> مع إيقاف التنفيذ الحساس حتى
            موافقتك، ومهارات قابلة لإعادة الاستخدام.
          </p>
          <div className="phase-progress" aria-label="التقدّم في مراحل المنصة: ثلاث مراحل من ست">
            {[0, 1, 2, 3, 4, 5].map((step) => (
              <span key={step} className={step <= 2 ? "is-done" : ""} />
            ))}
          </div>
        </div>
        <div className="workspace-row">
          <span className="workspace-avatar" aria-hidden="true">
            م
          </span>
          <div>
            <strong>مساحة عمل محلية</strong>
            <small>البيانات في قاعدة SQLite محلية</small>
          </div>
        </div>
      </div>
    </aside>
  );
}
