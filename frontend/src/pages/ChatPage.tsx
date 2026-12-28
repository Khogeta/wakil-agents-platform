import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowUp,
  BarChart3,
  BookOpen,
  Brain,
  Calculator,
  Check,
  Clock,
  Copy,
  FileText,
  Hash,
  Loader2,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Search,
  Sparkles,
  SquarePen,
  Users,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import type { Agent, Provider, Run, SkillInfo, ToolInfo } from "../types";
import { api, ApiError } from "../lib/api";
import {
  formatDateTime,
  formatDuration,
  formatNumber,
  providerEnvironment,
  providerTitle,
  relativeTime,
  toolTitle,
} from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";
import { AgentPicker } from "../components/AgentPicker";
import { ApprovalCard } from "../components/ApprovalCard";
import { BrandMark } from "../components/BrandMark";
import { MarkdownContent } from "../components/MarkdownContent";
import { RunInspector, StatusPill } from "../components/RunInspector";
import { SourceCitations } from "../components/SourceCitations";
import { collectRunCitations } from "../lib/citations";

interface ChatPageProps {
  agents: Agent[];
  selectedAgent: Agent | null;
  providers: Provider[];
  tools: ToolInfo[];
  skills: SkillInfo[];
  onSelectAgent: (agent: Agent) => void;
  onManageAgents: () => void;
  onOpenSidebar: () => void;
  onNewChat: () => void;
  onRunFinished: () => void | Promise<void>;
  /** تُبقي المحادثة محمّلة أثناء التنقل بين صفحات التطبيق حتى لا ينقطع تنفيذ المهمة الجارية. */
  hidden?: boolean;
}

interface ChatItem {
  id: string;
  role: "user" | "assistant";
  content?: string;
  task?: string;
  run?: Run;
  agentId?: string;
  agentName?: string;
  provider?: string;
  model?: string;
  icon?: Agent["icon"];
  color?: Agent["color"];
  pending?: boolean;
  error?: string;
  approvalError?: string;
  createdAt: string;
}

interface Suggestion {
  title: string;
  prompt: string;
  icon: LucideIcon;
  tone: "teal" | "amber" | "violet" | "sky";
}

export const CHAT_STORAGE_KEY = "wakil:chat:v1";

function loadMessages(): ChatItem[] {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return (parsed as ChatItem[])
      .filter((item) => item && (item.role === "user" || item.role === "assistant"))
      .map((item) =>
        item.role === "assistant" && item.pending
          ? {
              ...item,
              pending: false,
              error: "انقطع الاتصال أثناء تنفيذ هذه المهمة قبل اكتمالها. أعد إرسالها لمحاولة جديدة.",
            }
          : item,
      );
  } catch {
    return [];
  }
}

function suggestionsFor(agent: Agent | null, tools: ToolInfo[]): Suggestion[] {
  if (!agent) return [];
  const hasFile = agent.tools.includes("file_reader");
  const hasDb = agent.tools.includes("database_lookup");
  const hasCalc = agent.tools.includes("calculator");
  const hasDocuments = agent.tools.includes("document_search");

  if (hasDocuments && !hasFile && !hasDb) {
    return [
      {
        title: "سياسة الإجازات",
        prompt: "ابحث في المستندات المرفوعة عن مدة الإجازة السنوية والإجازة المرضية واذكر المصادر.",
        icon: FileText,
        tone: "teal",
      },
      {
        title: "أهم البنود المالية",
        prompt: "ابحث في المستندات المرفوعة عن حدود الاعتماد المالي وسياسات التسعير واذكر المصادر.",
        icon: Search,
        tone: "sky",
      },
      {
        title: "أهم البنود في المستندات",
        prompt: "لخّص أهم البنود الواردة في المستندات المرفوعة مع الإشارة إلى المرجع والملف.",
        icon: Sparkles,
        tone: "amber",
      },
    ];
  }

  if (hasDb && hasFile && !hasCalc) {
    return [
      {
        title: "تقرير أداء المبيعات",
        prompt: "أعد تقريراً مختصراً عن أداء المبيعات الشهرية مع أبرز المخاطر والتوصيات.",
        icon: FileText,
        tone: "violet",
      },
      {
        title: "المخاطر والتوصيات",
        prompt: "أعد تقريراً تنفيذياً عن المخاطر والتوصيات المستخلصة من أداء المبيعات الشهرية.",
        icon: BarChart3,
        tone: "amber",
      },
      {
        title: "تقرير العملاء",
        prompt: "أعد تقريراً عن توزيع العملاء حسب الشريحة وأبرز العملاء من حيث القيمة الشرائية.",
        icon: Users,
        tone: "sky",
      },
      {
        title: "تقرير الموظفين",
        prompt: "أعد تقريراً عن توزيع الموظفين على الأقسام وأبرز الموظفين أداءً.",
        icon: FileText,
        tone: "teal",
      },
    ];
  }

  if (hasDb) {
    const items: Suggestion[] = [
      {
        title: "أداء المبيعات الشهرية",
        prompt: "حلّل أداء المبيعات الشهرية لعام 2025 وحدّد أفضل وأضعف الأشهر.",
        icon: BarChart3,
        tone: "amber",
      },
      {
        title: "المنتجات في الربع الرابع",
        prompt: "حلّل أداء المنتجات في الربع الرابع من عام 2025 وحدّد الأعلى إيراداً.",
        icon: Activity,
        tone: "teal",
      },
      {
        title: "أبرز العملاء",
        prompt: "من هم أبرز العملاء من حيث القيمة الشرائية؟ وما توزيعهم حسب الشريحة؟",
        icon: Users,
        tone: "sky",
      },
    ];
    if (hasCalc) {
      items.push({
        title: "حساب خصم",
        prompt: "ما قيمة خصم 15% على مبلغ 2400 ريال؟",
        icon: Calculator,
        tone: "violet",
      });
    } else if (hasFile) {
      items.push({
        title: "ملخص دليل التسعير",
        prompt: "لخّص أبرز باقات الأسعار والخصومات في دليل التسعير.",
        icon: BookOpen,
        tone: "violet",
      });
    }
    return items;
  }

  if (hasFile) {
    const items: Suggestion[] = [
      {
        title: "سياسة الإجازات",
        prompt: "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازة التي يمكن ترحيلها إلى السنة التالية؟",
        icon: FileText,
        tone: "teal",
      },
      {
        title: "دليل التسعير",
        prompt: "لخّص أبرز باقات الأسعار والخصومات في دليل التسعير.",
        icon: BookOpen,
        tone: "amber",
      },
      {
        title: "نظرة عامة على الشركة",
        prompt: "ما هي منتجات الشركة وأهدافها لعام 2026 وفق نظرة عامة على الشركة؟",
        icon: Search,
        tone: "sky",
      },
      {
        title: "الإجازة المرضية",
        prompt: "ما شروط الإجازة المرضية وحدودها السنوية؟",
        icon: FileText,
        tone: "violet",
      },
    ];
    if (hasDb) {
      items[3] = {
        title: "أداء المبيعات الشهرية",
        prompt: "حلّل أداء المبيعات الشهرية لعام 2025 وحدّد أفضل وأضعف الأشهر.",
        icon: BarChart3,
        tone: "violet",
      };
    }
    return items;
  }

  if (hasCalc) {
    return [
      {
        title: "حساب خصم",
        prompt: "ما قيمة خصم 15% على مبلغ 2400 ريال؟",
        icon: Calculator,
        tone: "teal",
      },
      {
        title: "عملية مركبة",
        prompt: "احسب (1250 * 0.15) + 200",
        icon: Sparkles,
        tone: "amber",
      },
      {
        title: "ما الذي تستطيع فعله؟",
        prompt: "ما الذي تستطيع فعله؟",
        icon: Search,
        tone: "sky",
      },
    ];
  }

  return [
    {
      title: "تعرّف على قدرات الوكيل",
      prompt: "ما الذي تستطيع فعله؟",
      icon: Sparkles,
      tone: "teal",
    },
  ];
}

function RunSummaryBar({ run, onInspect }: { run: Run; onInspect: () => void }) {
  const totalTokens = run.input_tokens + run.output_tokens;
  const tone =
    run.status === "completed" ? "" : run.status === "awaiting_approval" ? "is-awaiting" : "is-failed";
  return (
    <div className={`run-bar ${tone}`}>
      <StatusPill status={run.status} small />
      <span className="run-bar-stat" title="استدعاءات الأدوات">
        <Wrench size={13} /> {formatNumber(run.tool_calls)} أدوات
      </span>
      <span className="run-bar-stat" title="استدعاءات النموذج اللغوي">
        <Brain size={13} /> {formatNumber(run.llm_calls)} استدعاءات
      </span>
      <span className="run-bar-stat" title="مجموع رموز الإدخال والإخراج">
        <Hash size={13} /> {formatNumber(totalTokens)} رمز
      </span>
      <span className="run-bar-stat" title="زمن التنفيذ الكلي">
        <Clock size={13} /> {formatDuration(run.duration_ms)}
      </span>
      <button type="button" className="trace-btn" onClick={onInspect}>
        <Activity size={14} />
        أثر التنفيذ
      </button>
    </div>
  );
}

export function ChatPage({
  agents,
  selectedAgent,
  providers,
  tools,
  skills,
  onSelectAgent,
  onManageAgents,
  onOpenSidebar,
  onNewChat,
  onRunFinished,
  hidden = false,
}: ChatPageProps) {
  const [messages, setMessages] = useState<ChatItem[]>(loadMessages);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorRun, setInspectorRun] = useState<Run | null>(() => {
    const initial = loadMessages();
    for (let index = initial.length - 1; index >= 0; index -= 1) {
      if (initial[index].run) return initial[index].run ?? null;
    }
    return null;
  });
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const suggestions = useMemo(() => suggestionsFor(selectedAgent, tools), [selectedAgent, tools]);
  const selectedProvider = providers.find((provider) => provider.id === selectedAgent?.provider);
  const selectedTools = selectedAgent
    ? selectedAgent.tools.map((name) => ({ name, title: toolTitle(tools, name) }))
    : [];

  useEffect(() => {
    try {
      sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(messages));
    } catch {
      // تجاهل امتلاء مساحة التخزين المؤقتة؛ المحادثة تبقى في الذاكرة
    }
  }, [messages]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: messages.length > 1 ? "smooth" : "auto", block: "end" });
  }, [messages]);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setInspectorOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const copyAnswer = async (item: ChatItem) => {
    if (!item.run?.final_output) return;
    try {
      await navigator.clipboard.writeText(item.run.final_output);
      setCopiedId(item.id);
      window.setTimeout(() => setCopiedId((current) => (current === item.id ? null : current)), 1800);
    } catch {
      setCopiedId(null);
    }
  };

  const inspect = (run: Run) => {
    setInspectorRun(run);
    setInspectorOpen(true);
  };

  const submit = async (override?: string) => {
    const text = (override ?? input).trim();
    if (!text || pending || !selectedAgent) return;
    const agent = selectedAgent;
    const stamp = Date.now();
    const pendingId = `pending-${stamp}`;
    const userItem: ChatItem = {
      id: `user-${stamp}`,
      role: "user",
      content: text,
      createdAt: new Date().toISOString(),
    };
    const assistantItem: ChatItem = {
      id: pendingId,
      role: "assistant",
      task: text,
      pending: true,
      agentId: agent.id,
      agentName: agent.name,
      provider: agent.provider,
      model: agent.model,
      icon: agent.icon,
      color: agent.color,
      createdAt: new Date().toISOString(),
    };
    setMessages((previous) => [...previous, userItem, assistantItem]);
    setInput("");
    setPending(true);
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    try {
      const run = await api.createRun(agent.id, text);
      setMessages((previous) =>
        previous.map((item) =>
          item.id === pendingId
            ? {
                ...item,
                pending: false,
                run,
                task: run.task,
                agentName: run.agent_name,
                provider: run.provider,
                model: run.model,
                createdAt: run.created_at,
              }
            : item,
        ),
      );
      setInspectorRun(run);
      if (typeof window !== "undefined" && window.innerWidth >= 1100) {
        setInspectorOpen(true);
      }
      void onRunFinished();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر إرسال المهمة إلى الخادم. تحقق من الاتصال ثم أعد المحاولة.";
      setMessages((previous) =>
        previous.map((item) =>
          item.id === pendingId ? { ...item, pending: false, error: message } : item,
        ),
      );
    } finally {
      setPending(false);
      window.setTimeout(() => textareaRef.current?.focus(), 0);
    }
  };

  const decideApproval = async (item: ChatItem, decision: "approve" | "reject", note: string) => {
    if (!item.run || pending) return;
    const runId = item.run.id;
    setPending(true);
    setMessages((previous) =>
      previous.map((entry) =>
        entry.id === item.id ? { ...entry, pending: true, approvalError: undefined } : entry,
      ),
    );
    try {
      const run = await api.approveRun(runId, decision, note);
      setMessages((previous) =>
        previous.map((entry) =>
          entry.id === item.id
            ? {
                ...entry,
                pending: false,
                approvalError: undefined,
                error: undefined,
                run,
                task: run.task,
                agentName: run.agent_name,
                provider: run.provider,
                model: run.model,
                createdAt: run.created_at,
              }
            : entry,
        ),
      );
      setInspectorRun(run);
      void onRunFinished();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر إرسال قرارك إلى الخادم. تحقق من الاتصال ثم أعد المحاولة.";
      if (error instanceof ApiError && error.status === 409) {
        // حُسم القرار من واجهة أخرى (أو انتهت صلاحية الطلب)؛ نجلب أحدث حالة للتنفيذ.
        try {
          const latest = await api.run(runId);
          setMessages((previous) =>
            previous.map((entry) =>
              entry.id === item.id
                ? {
                    ...entry,
                    pending: false,
                    error: undefined,
                    approvalError:
                      latest.status === "awaiting_approval"
                        ? "تغيّرت حالة التنفيذ (رُبما حُسم القرار من نافذة أخرى). عُرضت أحدث حالة وطلب الموافقة الحالي."
                        : undefined,
                    run: latest,
                    task: latest.task,
                    agentName: latest.agent_name,
                    provider: latest.provider,
                    model: latest.model,
                    createdAt: latest.created_at,
                  }
                : entry,
            ),
          );
          setInspectorRun(latest);
          void onRunFinished();
          return;
        } catch {
          // إذا فشل جلب الحالة نعرض رسالة الخطأ الأصلية أدناه.
        }
      }
      setMessages((previous) =>
        previous.map((entry) =>
          entry.id === item.id ? { ...entry, pending: false, approvalError: message } : entry,
        ),
      );
    } finally {
      setPending(false);
    }
  };

  const retry = (item: ChatItem) => {
    if (!item.task || pending) return;
    setMessages((previous) => {
      const index = previous.findIndex((entry) => entry.id === item.id);
      return previous.filter((entry, entryIndex) => {
        if (entry.id === item.id) return false;
        const before = previous[entryIndex + 1];
        return !(entryIndex === index - 1 && before?.id === item.id && entry.role === "user");
      });
    });
    void submit(item.task);
  };

  const onTextareaKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  };

  const handleInput = (value: string) => {
    setInput(value);
    const element = textareaRef.current;
    if (element) {
      element.style.height = "auto";
      element.style.height = `${Math.min(element.scrollHeight, 180)}px`;
    }
  };

  const startSuggestion = (suggestion: Suggestion) => {
    if (pending || !selectedAgent) return;
    void submit(suggestion.prompt);
  };

  const hasConversation = messages.length > 0;

  return (
    <section
      className="chat-page"
      aria-label="محادثة الوكلاء"
      aria-hidden={hidden || undefined}
      style={hidden ? { display: "none" } : undefined}
    >
      <header className="chat-topbar">
        <div className="topbar-start">
          <button className="icon-btn mobile-menu-btn" onClick={onOpenSidebar} aria-label="فتح القائمة">
            <Menu size={20} />
          </button>
          <AgentPicker
            agents={agents}
            selected={selectedAgent}
            providers={providers}
            tools={tools}
            onSelect={onSelectAgent}
            onManage={onManageAgents}
          />
          {selectedAgent && (
            <span className="model-chip" title="النموذج اللغوي الذي يستخدمه الوكيل المحدد">
              <span className="model-dot" aria-hidden="true" />
              <span className="model-provider">{providerTitle(providers, selectedAgent.provider)}</span>
              <code dir="ltr">{selectedAgent.model}</code>
              <span className="model-env">{providerEnvironment(selectedProvider)}</span>
            </span>
          )}
        </div>
        <div className="topbar-end">
          <button
            type="button"
            className={`icon-btn ${inspectorOpen ? "is-active" : ""}`}
            onClick={() => setInspectorOpen((value) => !value)}
            aria-label={inspectorOpen ? "إخفاء أثر التنفيذ" : "عرض أثر التنفيذ"}
            title={inspectorOpen ? "إخفاء أثر التنفيذ" : "عرض أثر التنفيذ"}
          >
            {inspectorOpen ? <PanelLeftClose size={19} /> : <PanelLeftOpen size={19} />}
          </button>
          <button
            type="button"
            className="icon-btn"
            onClick={onNewChat}
            aria-label="بدء محادثة جديدة"
            title="محادثة جديدة"
          >
            <SquarePen size={18} />
          </button>
        </div>
      </header>

      <div className="chat-body">
        <div className="chat-main">
          <div className="thread-scroll">
            {!hasConversation ? (
              <div className="chat-empty">
                {selectedAgent ? (
                  <>
                    <div className="hero-mark">
                      <BrandMark size="lg" />
                    </div>
                    <p className="hero-eyebrow">
                      <AgentAvatar icon={selectedAgent.icon} color={selectedAgent.color} size={22} />
                      الوكيل المحدد: {selectedAgent.name}
                    </p>
                    <h1>كيف يمكنني مساعدتك اليوم؟</h1>
                    <p className="hero-sub">
                      {selectedAgent.description ||
                        "اختر مهمة جاهزة أدناه أو اكتب مهمتك، وسأخطّط لها وأنفّذها بالأدوات المصرّح بها."}
                    </p>
                    <div className="suggestion-grid">
                      {suggestions.map((suggestion) => {
                        const Icon = suggestion.icon;
                        return (
                          <button
                            key={suggestion.title}
                            type="button"
                            className={`suggestion-card tone-${suggestion.tone}`}
                            onClick={() => startSuggestion(suggestion)}
                            disabled={pending}
                          >
                            <span className="suggestion-icon">
                              <Icon size={18} />
                            </span>
                            <span className="suggestion-body">
                              <strong>{suggestion.title}</strong>
                              <span>{suggestion.prompt}</span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                    <p className="hero-footnote">
                      <Wrench size={13} />
                      الأدوات المصرّح بها لهذا الوكيل:{" "}
                      {selectedTools.length
                        ? selectedTools.map((tool) => tool.title).join("، ")
                        : "لا توجد أدوات مفعّلة بعد"}
                    </p>
                  </>
                ) : (
                  <div className="chat-empty no-agent">
                    <span className="inspector-empty-icon">
                      <Sparkles size={26} />
                    </span>
                    <h1>ابدأ بإنشاء وكيلك الأول</h1>
                    <p className="hero-sub">
                      لا يوجد وكلاء في مساحة العمل بعد. أنشئ وكيلاً، وحدّد تعليماته ونموذجه والأدوات
                      المصرّح بها، ثم عُد إلى هنا لتشغيله.
                    </p>
                    <button type="button" className="btn btn-primary" onClick={onManageAgents}>
                      الانتقال إلى الوكلاء
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="thread">
                {messages.map((item) => {
                  if (item.role === "user") {
                    return (
                      <div key={item.id} className="message-row user-row">
                        <div className="user-bubble" title={formatDateTime(item.createdAt)}>
                          {item.content}
                        </div>
                      </div>
                    );
                  }

                  const run = item.run;
                  const providerId = run?.provider ?? item.provider ?? "demo";
                  return (
                    <div key={item.id} className="message-row assistant-row">
                      <AgentAvatar
                        icon={item.icon ?? "sparkles"}
                        color={item.color ?? "teal"}
                        size={34}
                      />
                      <div className="assistant-main">
                        <div className="assistant-head">
                          <strong>{run?.agent_name ?? item.agentName ?? "وكيل"}</strong>
                          <span className="assistant-model">
                            {providerTitle(providers, providerId)}
                            <code dir="ltr">{run?.model ?? item.model}</code>
                          </span>
                          <span className="assistant-time" title={formatDateTime(run?.created_at ?? item.createdAt)}>
                            {relativeTime(run?.created_at ?? item.createdAt)}
                          </span>
                          {run?.final_output && (
                            <button
                              type="button"
                              className="copy-btn"
                              onClick={() => copyAnswer(item)}
                              aria-label="نسخ الإجابة"
                              title={copiedId === item.id ? "تم نسخ الإجابة" : "نسخ الإجابة"}
                            >
                              {copiedId === item.id ? <Check size={14} /> : <Copy size={14} />}
                            </button>
                          )}
                        </div>

                        {item.pending && (
                          <div className="thinking" role="status" aria-live="polite">
                            <span className="thinking-dots" aria-hidden="true">
                              <i />
                              <i />
                              <i />
                            </span>
                            <span>
                              {run?.status === "awaiting_approval"
                                ? "جارٍ إرسال قرارك واستئناف تنفيذ المهمة…"
                                : "جارٍ تحليل المهمة واختيار الأدوات المناسبة…"}
                            </span>
                          </div>
                        )}

                        {!item.pending && run && run.status === "completed" && (
                          <>
                            {run.output_truncated && (
                              <div className="run-truncated-note" role="status">
                                <AlertTriangle size={17} />
                                <div>
                                  <strong>توقفت الإجابة عند سقف رموز الإخراج</strong>
                                  <p>
                                    قد تكون الإجابة غير مكتملة. ارفع «سقف رموز الإخراج» من إعدادات
                                    الوكيل ثم أعد المحاولة للحصول على رد أطول.
                                  </p>
                                </div>
                              </div>
                            )}
                            <MarkdownContent content={run.final_output} />
                            <SourceCitations citations={collectRunCitations(run)} />
                            <RunSummaryBar run={run} onInspect={() => inspect(run)} />
                          </>
                        )}

                        {!item.pending && run && run.status === "awaiting_approval" && (
                          <>
                            {run.pending_approval ? (
                              <ApprovalCard
                                key={`${run.id}-${run.pending_approval.tool_call_id}`}
                                approval={run.pending_approval}
                                busy={pending}
                                error={item.approvalError}
                                onApprove={(note) => decideApproval(item, "approve", note)}
                                onReject={(note) => decideApproval(item, "reject", note)}
                              />
                            ) : (
                              <div className="run-truncated-note" role="status">
                                <Clock size={17} />
                                <div>
                                  <strong>التنفيذ بانتظار موافقة بشرية</strong>
                                  <p>سيستأنف التنفيذ تلقائياً بعد صدور قرارك من سجل التنفيذ.</p>
                                </div>
                              </div>
                            )}
                            <RunSummaryBar run={run} onInspect={() => inspect(run)} />
                          </>
                        )}

                        {!item.pending &&
                          run &&
                          run.status !== "completed" &&
                          run.status !== "awaiting_approval" && (
                          <>
                            <div className="run-error-card" role="alert">
                              <AlertCircle size={18} />
                              <div>
                                <strong>لم تكتمل المهمة</strong>
                                <p>{run.error || "حدث خطأ أثناء التنفيذ. راجع أثر التنفيذ لمعرفة التفاصيل."}</p>
                              </div>
                            </div>
                            <RunSummaryBar run={run} onInspect={() => inspect(run)} />
                          </>
                        )}

                        {!item.pending && !run && item.error && (
                          <div className="run-error-card" role="alert">
                            <AlertCircle size={18} />
                            <div>
                              <strong>تعذّر إرسال المهمة</strong>
                              <p>{item.error}</p>
                              {item.task && (
                                <button type="button" className="btn btn-ghost btn-small" onClick={() => retry(item)}>
                                  إعادة المحاولة
                                </button>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
                <div ref={bottomRef} />
              </div>
            )}
          </div>

          <div className="composer-zone">
            <div className={`composer ${pending ? "is-pending" : ""}`}>
              <textarea
                ref={textareaRef}
                className="composer-input"
                dir="rtl"
                rows={1}
                value={input}
                onChange={(event) => handleInput(event.target.value)}
                onKeyDown={onTextareaKeyDown}
                placeholder={
                  !selectedAgent
                    ? "أنشئ وكيلاً أولاً لتتمكن من إرسال مهمة…"
                    : pending
                      ? "جارٍ تنفيذ المهمة الحالية…"
                      : "اكتب مهمتك هنا…"
                }
                maxLength={4000}
                disabled={!selectedAgent || pending}
                aria-label="نص المهمة"
              />
              <div className="composer-bottom">
                <div className="composer-tools">
                  <button
                    type="button"
                    className="composer-icon-btn"
                    disabled
                    title="إرفاق الملفات غير متاح حالياً"
                    aria-label="إرفاق ملف — غير متاح حالياً"
                  >
                    <Paperclip size={17} />
                  </button>
                  {selectedTools.length > 0 && (
                    <div className="composer-chips" aria-label="الأدوات المصرّح بها للوكيل">
                      {selectedTools.map((tool) => (
                        <span key={tool.name} className="composer-chip" title={`أداة مفعّلة: ${tool.title}`}>
                          <Wrench size={11} />
                          {tool.title}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="send-btn"
                  onClick={() => void submit()}
                  disabled={pending || !selectedAgent || !input.trim()}
                  aria-label="إرسال المهمة"
                  title="إرسال المهمة (مفتاح Enter)"
                >
                  {pending ? <Loader2 size={18} className="spin" /> : <ArrowUp size={19} />}
                </button>
              </div>
            </div>
            <p className="composer-hint">
              {selectedAgent?.provider === "demo"
                ? "الوضع التجريبي المحلي: تُستدعى الأدوات فعلياً وتُصاغ الإجابة من نتائجها."
                : "قد يخطئ الوكيل؛ تحقّق من المعلومات المهمة قبل الاعتماد عليها."}{" "}
              <span>
                <kbd>Enter</kbd> للإرسال، و<kbd>Shift</kbd>+<kbd>Enter</kbd> لسطر جديد
              </span>
            </p>
          </div>
        </div>

        {inspectorOpen && (
          <>
            <button
              type="button"
              className="inspector-scrim"
              onClick={() => setInspectorOpen(false)}
              aria-label="إغلاق أثر التنفيذ"
            />
            <aside className="inspector-shell">
              <RunInspector
                run={inspectorRun}
                providers={providers}
                tools={tools}
                skills={skills}
                onClose={() => setInspectorOpen(false)}
              />
            </aside>
          </>
        )}
      </div>
    </section>
  );
}
