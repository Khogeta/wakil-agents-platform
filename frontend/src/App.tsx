import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, Loader2, RefreshCw } from "lucide-react";
import type {
  Agent,
  DocumentInfo,
  Integration,
  Provider,
  RouteName,
  RouteState,
  Run,
  SkillCatalog,
  Stats,
  StorageInfo,
  ToolInfo,
} from "./types";
import { api, ApiError } from "./lib/api";
import { BrandMark } from "./components/BrandMark";
import { Sidebar } from "./components/Sidebar";
import { CHAT_STORAGE_KEY, ChatPage } from "./pages/ChatPage";
import { AgentsPage } from "./pages/AgentsPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { HistoryPage } from "./pages/HistoryPage";
import { IntegrationsPage } from "./pages/IntegrationsPage";
import { MonitoringPage } from "./pages/MonitoringPage";
import { ProvidersPage } from "./pages/ProvidersPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SkillsPage } from "./pages/SkillsPage";
import { ToolsPage } from "./pages/ToolsPage";

type ToastTone = "success" | "error" | "info";

interface ToastState {
  id: number;
  message: string;
  tone: ToastTone;
}

const ROUTE_NAMES: RouteName[] = [
  "chat",
  "agents",
  "history",
  "monitoring",
  "tools",
  "skills",
  "documents",
  "providers",
  "integrations",
  "settings",
];
const SELECTED_AGENT_KEY = "wakil:selected-agent";
const EMPTY_SKILL_CATALOG: SkillCatalog = { items: [], errors: [], count: 0, loaded_at: "" };

function parseRoute(): RouteState {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [path, queryString = ""] = raw.split("?");
  const name = (ROUTE_NAMES as string[]).includes(path) ? (path as RouteName) : "chat";
  const params = new URLSearchParams(queryString);
  const rawRun = Number(params.get("run"));
  const runId = Number.isInteger(rawRun) && rawRun > 0 ? rawRun : null;
  const rawOrchestration = Number(params.get("orchestration"));
  const orchestrationId =
    Number.isInteger(rawOrchestration) && rawOrchestration > 0 ? rawOrchestration : null;
  return {
    name,
    runId: orchestrationId !== null ? null : runId,
    orchestrationId,
  };
}

function routeHash(
  name: RouteName,
  runId: number | null = null,
  orchestrationId: number | null = null,
): string {
  if (orchestrationId !== null) return `#/${name}?orchestration=${orchestrationId}`;
  return runId ? `#/${name}?run=${runId}` : `#/${name}`;
}

function App() {
  const [route, setRoute] = useState<RouteState>(() => parseRoute());
  const [bootLoading, setBootLoading] = useState(true);
  const [bootError, setBootError] = useState("");

  const [agents, setAgents] = useState<Agent[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [skillCatalog, setSkillCatalog] = useState<SkillCatalog>(EMPTY_SKILL_CATALOG);
  const [documents, setDocuments] = useState<DocumentInfo[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [storage, setStorage] = useState<StorageInfo | null>(null);
  const [recentRuns, setRecentRuns] = useState<Run[]>([]);

  const [selectedAgentId, setSelectedAgentId] = useState<string>(() => {
    try {
      return localStorage.getItem(SELECTED_AGENT_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [chatResetKey, setChatResetKey] = useState(0);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const toastTimer = useRef<number | null>(null);

  const notify = useCallback((message: string, tone: ToastTone = "success") => {
    setToast({ id: Date.now(), message, tone });
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(
      () => setToast(null),
      tone === "error" ? 5200 : 3400,
    );
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimer.current) window.clearTimeout(toastTimer.current);
    };
  }, []);

  useEffect(() => {
    const onHashChange = () => setRoute(parseRoute());
    window.addEventListener("hashchange", onHashChange);
    if (!window.location.hash) {
      window.history.replaceState(null, "", "#/chat");
    }
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const boot = useCallback(async () => {
    setBootLoading(true);
    setBootError("");
    try {
      const [
        agentsData,
        providersData,
        toolsData,
        integrationsData,
        skillsData,
        documentsData,
        statsData,
        storageData,
        runsData,
      ] = await Promise.all([
        api.agents(),
        api.providers(),
        api.tools(),
        api.integrations(),
        api.skills(),
        api.documents(),
        api.stats(),
        api.storage(),
        api.runs({ limit: 8 }),
      ]);
      setAgents(agentsData);
      setProviders(providersData);
      setTools(toolsData);
      setIntegrations(integrationsData);
      setSkillCatalog(skillsData);
      setDocuments(documentsData);
      setStats(statsData);
      setStorage(storageData);
      setRecentRuns(runsData.items);
    } catch (error) {
      setBootError(
        error instanceof ApiError
          ? error.message
          : "تعذّر الاتصال بخادم منصة «وكيل». تأكد من تشغيل الخادم الخلفي ثم أعد المحاولة.",
      );
    } finally {
      setBootLoading(false);
    }
  }, []);

  useEffect(() => {
    void boot();
  }, [boot]);

  const refreshCore = useCallback(async () => {
    try {
      const [
        agentsData,
        toolsData,
        integrationsData,
        skillsData,
        documentsData,
        statsData,
        runsData,
      ] = await Promise.all([
        api.agents(),
        api.tools(),
        api.integrations(),
        api.skills(),
        api.documents(),
        api.stats(),
        api.runs({ limit: 8 }),
      ]);
      setAgents(agentsData);
      setTools(toolsData);
      setIntegrations(integrationsData);
      setSkillCatalog(skillsData);
      setDocuments(documentsData);
      setStats(statsData);
      setRecentRuns(runsData.items);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "تعذّر تحديث بيانات مساحة العمل.";
      notify(message, "error");
    }
  }, [notify]);

  const reloadSkillCatalog = useCallback(async (): Promise<SkillCatalog> => {
    const catalog = await api.reloadSkills();
    setSkillCatalog(catalog);
    await refreshCore();
    return catalog;
  }, [refreshCore]);

  useEffect(() => {
    if (agents.length === 0) return;
    if (!selectedAgentId || !agents.some((agent) => agent.id === selectedAgentId)) {
      const nextId = agents[0].id;
      setSelectedAgentId(nextId);
      try {
        localStorage.setItem(SELECTED_AGENT_KEY, nextId);
      } catch {
        // التخزين المحلي غير متاح؛ الاختيار يبقى في الذاكرة
      }
    }
  }, [agents, selectedAgentId]);

  const selectAgent = useCallback((agent: Agent) => {
    setSelectedAgentId(agent.id);
    try {
      localStorage.setItem(SELECTED_AGENT_KEY, agent.id);
    } catch {
      // تجاهل
    }
  }, []);

  const navigate = useCallback(
    (name: RouteName, runId: number | null = null, orchestrationId: number | null = null) => {
      const next = routeHash(name, runId, orchestrationId);
      if (window.location.hash === next) {
        setRoute(parseRoute());
      } else {
        window.location.hash = next;
      }
      setSidebarOpen(false);
    },
    [],
  );

  const openRun = useCallback(
    (runId: number) => {
      navigate("history", runId);
    },
    [navigate],
  );

  const openOrchestration = useCallback(
    (orchestrationId: number) => {
      navigate("history", null, orchestrationId);
    },
    [navigate],
  );

  const newChat = useCallback(() => {
    try {
      sessionStorage.removeItem(CHAT_STORAGE_KEY);
    } catch {
      // تجاهل
    }
    setChatResetKey((key) => key + 1);
    navigate("chat");
  }, [navigate]);

  const openChatWithAgent = useCallback(
    (agent: Agent) => {
      selectAgent(agent);
      navigate("chat");
    },
    [navigate, selectAgent],
  );

  const handleProviderUpdated = useCallback((updated: Provider) => {
    setProviders((previous) =>
      previous.map((provider) => (provider.id === updated.id ? updated : provider)),
    );
  }, []);

  const handleStorageUpdated = useCallback(async (updated: StorageInfo) => {
    setStorage(updated);
    // قد يتغير مجلد مكتبة المهارات، لذا نعيد تحميل الكتالوج من الموقع الفعّال الجديد.
    try {
      setSkillCatalog(await api.reloadSkills());
    } catch {
      // نُبقي الكتالوج المعروض إن فشل التحديث؛ يمكن إعادة التحميل يدوياً من صفحة المهارات.
    }
  }, []);

  if (bootLoading) {
    return (
      <div className="boot-screen" dir="rtl">
        <BrandMark size="lg" />
        <h1>وكيل</h1>
        <p>جارٍ تجهيز مساحة العمل وبيانات الوكلاء…</p>
        <Loader2 size={22} className="spin boot-spinner" />
      </div>
    );
  }

  if (bootError) {
    return (
      <div className="boot-screen" dir="rtl">
        <span className="boot-error-icon">
          <AlertTriangle size={30} />
        </span>
        <h1>تعذّر تشغيل مساحة العمل</h1>
        <p>{bootError}</p>
        <button type="button" className="btn btn-primary" onClick={() => void boot()}>
          <RefreshCw size={16} />
          إعادة المحاولة
        </button>
      </div>
    );
  }

  const selectedAgent = agents.find((agent) => agent.id === selectedAgentId) ?? null;

  return (
    <div className="app-shell" dir="rtl">
      <Sidebar
        route={route}
        agents={agents}
        providers={providers}
        stats={stats}
        recentRuns={recentRuns}
        skillCount={skillCatalog.items.length}
        documentCount={documents.length}
        providerReadyCount={providers.filter((provider) => provider.configured && !provider.is_demo).length}
        toolCount={tools.length}
        integrationCount={integrations.length}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onNavigate={(name) => navigate(name)}
        onOpenRun={openRun}
        onNewChat={newChat}
      />
      <button
        type="button"
        className={`sidebar-scrim ${sidebarOpen ? "is-visible" : ""}`}
        onClick={() => setSidebarOpen(false)}
        aria-label="إغلاق القائمة الجانبية"
        tabIndex={sidebarOpen ? 0 : -1}
      />

      <main className="app-main">
        {/* تبقى المحادثة محمّلة دائماً حتى يستمر الطلب الجاري عند التنقل إلى تبويب آخر */}
        <ChatPage
          key={chatResetKey}
          hidden={route.name !== "chat"}
          agents={agents}
          selectedAgent={selectedAgent}
          providers={providers}
          tools={tools}
          skills={skillCatalog.items}
          onSelectAgent={selectAgent}
          onManageAgents={() => navigate("agents")}
          onOpenSidebar={() => setSidebarOpen(true)}
          onNewChat={newChat}
          onRunFinished={refreshCore}
        />
        {route.name === "agents" && (
          <AgentsPage
            agents={agents}
            providers={providers}
            tools={tools}
            skills={skillCatalog.items}
            onRefresh={refreshCore}
            onOpenChat={openChatWithAgent}
            onManageProviders={() => navigate("providers")}
            notify={notify}
          />
        )}
        {route.name === "history" && (
          <HistoryPage
            agents={agents}
            providers={providers}
            tools={tools}
            skills={skillCatalog.items}
            stats={stats}
            runId={route.runId}
            orchestrationId={route.orchestrationId}
            onOpenRun={openRun}
            onOpenOrchestration={openOrchestration}
            onCloseRun={() => navigate("history")}
            onRefreshCore={refreshCore}
            onGoChat={() => navigate("chat")}
          />
        )}
        {route.name === "monitoring" && (
          <MonitoringPage
            providers={providers}
            onOpenRun={openRun}
            notify={notify}
          />
        )}
        {route.name === "skills" && (
          <SkillsPage
            agents={agents}
            skills={skillCatalog}
            tools={tools}
            onReloadSkills={reloadSkillCatalog}
            onManageAgents={() => navigate("agents")}
            notify={notify}
          />
        )}
        {route.name === "documents" && (
          <DocumentsPage
            documents={documents}
            onRefresh={refreshCore}
            onManageAgents={() => navigate("agents")}
            notify={notify}
          />
        )}
        {route.name === "tools" && (
          <ToolsPage
            tools={tools}
            storage={storage}
            skillCount={skillCatalog.items.length}
            onManageIntegrations={() => navigate("integrations")}
            onManageStorage={() => navigate("settings")}
          />
        )}
        {route.name === "integrations" && (
          <IntegrationsPage
            integrations={integrations}
            onRefresh={refreshCore}
            onManageAgents={() => navigate("agents")}
            notify={notify}
          />
        )}
        {route.name === "providers" && (
          <ProvidersPage
            providers={providers}
            onProviderUpdated={handleProviderUpdated}
            onManageAgents={() => navigate("agents")}
            notify={notify}
          />
        )}
        {route.name === "settings" && (
          <SettingsPage storage={storage} onUpdated={handleStorageUpdated} notify={notify} />
        )}
      </main>

      {toast && (
        <div key={toast.id} className={`toast toast-${toast.tone}`} role="status" aria-live="polite">
          {toast.tone === "success" && <CheckCircle2 size={18} />}
          {toast.tone === "error" && <AlertCircle size={18} />}
          {toast.tone === "info" && <Info size={18} />}
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  );
}

export default App;
