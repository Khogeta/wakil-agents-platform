import {
  BarChart3,
  Bot,
  ChevronLeft,
  Files,
  History,
  MessageSquareText,
  Plug,
  Plus,
  PlugZap,
  Puzzle,
  Settings,
  Workflow,
  Wrench,
  X,
} from "lucide-react";
import type { Agent, Provider, RouteName, RouteState, Run, Stats } from "../types";
import { providerTitle, relativeTime, statusLabel, truncate } from "../lib/format";
import { BrandMark } from "./BrandMark";
import { ThemeSwitcher } from "./ThemeSwitcher";

interface SidebarProps {
  route: RouteState;
  agents: Agent[];
  providers: Provider[];
  stats: Stats | null;
  recentRuns: Run[];
  skillCount: number;
  documentCount: number;
  providerReadyCount: number;
  toolCount: number;
  integrationCount: number;
  open: boolean;
  onClose: () => void;
  onNavigate: (name: RouteName) => void;
  onOpenRun: (runId: number) => void;
  onNewChat: () => void;
}

interface ModelInvocation {
  key: string;
  runId: number;
  task: string;
  agentName: string;
  provider: string;
  model: string;
  llmCalls: number;
  totalTokens: number;
  createdAt: string;
  status: string;
}

const RECENT_INVOCATION_LIMIT = 8;

/**
 * يعرض آخر المهام التي استدعت النموذج اللغوي، صفاً واحداً لكل مهمة/تنفيذ.
 * قد تتضمن المهمة الواحدة عدة استدعاءات للنموذج (تخطيط ثم صياغة بعد الأدوات)،
 * لذلك نجمعها في صف واحد بدلاً من تكرار المهمة نفسها لكل استدعاء.
 */
function collectRecentInvocations(
  runs: Run[],
  limit: number = RECENT_INVOCATION_LIMIT,
): ModelInvocation[] {
  const invocations: ModelInvocation[] = [];
  for (const run of runs) {
    const llmSteps = run.steps.filter((step) => step.type === "llm");
    if (llmSteps.length === 0 && run.llm_calls <= 0) continue;
    const stepTokens = llmSteps.reduce(
      (sum, step) =>
        sum + Number(step.meta?.input_tokens ?? 0) + Number(step.meta?.output_tokens ?? 0),
      0,
    );
    const lastStepMeta = llmSteps[llmSteps.length - 1]?.meta ?? {};
    invocations.push({
      key: `${run.id}`,
      runId: run.id,
      task: run.task,
      agentName: run.agent_name,
      provider: run.provider,
      model: String(lastStepMeta.model ?? run.model ?? ""),
      llmCalls: run.llm_calls || llmSteps.length,
      totalTokens: stepTokens > 0 ? stepTokens : run.input_tokens + run.output_tokens,
      createdAt: run.created_at,
      status: run.status,
    });
    if (invocations.length >= limit) break;
  }
  return invocations;
}

const NAV_ITEMS: { name: RouteName; label: string; icon: typeof Bot; hint: string }[] = [
  { name: "chat", label: "المحادثة", icon: MessageSquareText, hint: "شغّل الوكلاء وتحدّث معهم" },
  { name: "agents", label: "الوكلاء", icon: Bot, hint: "أنشئ الوكلاء وعدّل إعداداتهم" },
  { name: "workflows", label: "التدفقات", icon: Workflow, hint: "فرق متعددة الوكلاء بمشرف يوزّع المهام، ونقاط حفظ، وتقييمات وانحدار" },
  { name: "documents", label: "المستندات", icon: Files, hint: "ارفع مستندات PDF و CSV وابحث فيها دلالياً مع مراجع للمصادر" },
  { name: "skills", label: "المهارات", icon: Puzzle, hint: "استعرض مكتبة المهارات واركبها على الوكلاء" },
  { name: "integrations", label: "التكاملات", icon: Plug, hint: "اربط أدوات خارجية عبر MCP و REST مع موافقة بشرية للعمليات الحساسة" },
  { name: "history", label: "سجل التنفيذ", icon: History, hint: "تتبّع الأثر والأداء والتكلفة" },
  { name: "monitoring", label: "المراقبة", icon: BarChart3, hint: "لوحات الأداء والجودة والكلفة وتكامل Langfuse" },
  { name: "tools", label: "الأدوات", icon: Wrench, hint: "استعرض سجل الأدوات وصلاحياتها" },
  { name: "providers", label: "المزوّدون", icon: PlugZap, hint: "أدخل مفاتيح API واضبط نماذج Ollama وLM Studio المحلية" },
  { name: "settings", label: "الإعدادات", icon: Settings, hint: "مواقع ملفات المعرفة والنسخ الاحتياطية ولقطات الشاشة والمستندات" },
];

export function Sidebar({
  route,
  agents,
  providers,
  stats,
  recentRuns,
  skillCount,
  documentCount,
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
  const recentInvocations = collectRecentInvocations(recentRuns);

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
                  : item.name === "documents"
                    ? documentCount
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

      <div className="sidebar-recent" aria-label="آخر استدعاءات النموذج">
        <div className="sidebar-section-head">
          <span className="sidebar-label">آخر استدعاءات النموذج</span>
          {recentInvocations.length > 0 && (
            <button className="sidebar-link" onClick={() => go("history")}>
              الكل
              <ChevronLeft size={13} />
            </button>
          )}
        </div>
        {recentInvocations.length === 0 ? (
          <p className="recent-empty">لا توجد استدعاءات بعد.</p>
        ) : (
          <ul className="recent-list">
            {recentInvocations.map((invocation) => (
              <li key={invocation.key}>
                <button
                  className="recent-run"
                  onClick={() => {
                    onOpenRun(invocation.runId);
                    onClose();
                  }}
                  title={`${invocation.task}\n${invocation.agentName} · ${providerTitle(
                    providers,
                    invocation.provider,
                  )} · ${invocation.model}${
                    invocation.llmCalls > 1 ? ` · ${invocation.llmCalls} استدعاءات نموذج` : ""
                  } · ${statusLabel(invocation.status)}${
                    invocation.totalTokens
                      ? ` · ${invocation.totalTokens} رمز`
                      : ""
                  }`}
                >
                  <span
                    className={`status-dot status-dot-${invocation.status}`}
                    aria-hidden="true"
                  />
                  <span className="recent-run-text">
                    <span className="recent-run-title">{truncate(invocation.task, 36)}</span>
                    <span className="recent-run-meta">
                      <code dir="ltr">{invocation.model}</code>
                      {invocation.llmCalls > 1
                        ? ` · ${invocation.llmCalls} استدعاءات`
                        : ""}
                      {" · "}
                      {relativeTime(invocation.createdAt)}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="sidebar-footer">
        <ThemeSwitcher />
        <div className="workspace-row">
          <img
            className="workspace-avatar"
            src="/workspace-logo.svg"
            alt=""
            aria-hidden="true"
            draggable={false}
          />
          <div>
            <strong>مساحة عمل محلية</strong>
            <small>البيانات في قاعدة SQLite محلية</small>
          </div>
        </div>
      </div>
    </aside>
  );
}
