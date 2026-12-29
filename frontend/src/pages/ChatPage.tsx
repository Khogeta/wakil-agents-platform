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
  Crown,
  FileText,
  Hash,
  Image as ImageIcon,
  Loader2,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  RotateCcw,
  Search,
  Sparkles,
  SquarePen,
  Users,
  Workflow,
  Wrench,
  X,
  type LucideIcon,
} from "lucide-react";
import type {
  Agent,
  AttachmentInfo,
  Provider,
  Run,
  SkillInfo,
  ToolInfo,
  WorkflowRun,
} from "../types";
import { api, ApiError } from "../lib/api";
import { RunFeedback } from "../components/RunFeedback";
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
import { OrchestrationInspector } from "../components/OrchestrationInspector";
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

interface ChatTeamMember {
  id: string;
  name: string;
  icon: Agent["icon"];
  color: Agent["color"];
}

interface ChatItem {
  id: string;
  role: "user" | "assistant";
  content?: string;
  task?: string;
  attachments?: AttachmentInfo[];
  run?: Run;
  orchestration?: WorkflowRun;
  mode?: "single" | "orchestration";
  team?: ChatTeamMember[];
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

type InspectorTarget =
  | { kind: "run"; run: Run }
  | { kind: "orchestration"; run: WorkflowRun };

interface Suggestion {
  title: string;
  prompt: string;
  icon: LucideIcon;
  tone: "teal" | "amber" | "violet" | "sky";
}

export const CHAT_STORAGE_KEY = "wakil:chat:v1";
const CHAT_MULTI_MODE_KEY = "wakil:chat:multi-mode:v1";
const CHAT_TEAM_KEY = "wakil:chat:team:v1";

function loadMultiMode(): boolean {
  try {
    return localStorage.getItem(CHAT_MULTI_MODE_KEY) === "1";
  } catch {
    return false;
  }
}

function loadTeamIds(): string[] {
  try {
    const raw = localStorage.getItem(CHAT_TEAM_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string" && item.length > 0);
  } catch {
    return [];
  }
}

const MAX_ATTACHMENTS = 5;
const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024;
const ATTACHMENT_KIND_LABELS: Record<string, string> = {
  image: "صورة",
  pdf: "PDF",
  docx: "Word",
  xlsx: "Excel",
  pptx: "PowerPoint",
  odt: "OpenDocument",
  ods: "OpenDocument",
  odp: "OpenDocument",
  rtf: "RTF",
  markdown: "Markdown",
  csv: "CSV",
  code: "كود",
  data: "بيانات",
  text: "نص",
};

function attachmentKindLabel(kind: string): string {
  return ATTACHMENT_KIND_LABELS[kind] ?? (kind ? kind.toUpperCase() : "ملف");
}

function attachmentMeta(attachment: AttachmentInfo): string {
  const parts = [attachmentKindLabel(attachment.kind)];
  if (attachment.kind === "image" && attachment.width && attachment.height) {
    parts.push(`${attachment.width}×${attachment.height}`);
  }
  if (attachment.truncated) parts.push("نص مقتطع");
  return parts.join(" · ");
}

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

function RunSummaryBar({
  run,
  onInspect,
  onRunUpdated,
}: {
  run: Run;
  onInspect: () => void;
  onRunUpdated?: (run: Run) => void;
}) {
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
      <RunFeedback run={run} compact onChange={onRunUpdated} />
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
  const [attachments, setAttachments] = useState<AttachmentInfo[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTarget, setInspectorTarget] = useState<InspectorTarget | null>(() => {
    const initial = loadMessages();
    for (let index = initial.length - 1; index >= 0; index -= 1) {
      if (initial[index].orchestration) {
        return { kind: "orchestration", run: initial[index].orchestration as WorkflowRun };
      }
      if (initial[index].run) return { kind: "run", run: initial[index].run as Run };
    }
    return null;
  });
  const [multiMode, setMultiMode] = useState(loadMultiMode);
  const [teamIds, setTeamIds] = useState<string[]>(loadTeamIds);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const suggestions = useMemo(() => suggestionsFor(selectedAgent, tools), [selectedAgent, tools]);
  const selectedProvider = providers.find((provider) => provider.id === selectedAgent?.provider);
  const selectedTools = selectedAgent
    ? selectedAgent.tools.map((name) => ({ name, title: toolTitle(tools, name) }))
    : [];
  const teamAgents = useMemo(
    () =>
      teamIds
        .filter((id) => id !== selectedAgent?.id)
        .map((id) => agents.find((agent) => agent.id === id))
        .filter((agent): agent is Agent => Boolean(agent)),
    [agents, selectedAgent?.id, teamIds],
  );
  const orchestrationActive = Boolean(multiMode && selectedAgent && teamAgents.length > 0);

  useEffect(() => {
    setTeamIds((previous) => {
      const pruned = previous.filter(
        (id) => id !== selectedAgent?.id && agents.some((agent) => agent.id === id),
      );
      return pruned.length === previous.length ? previous : pruned;
    });
  }, [agents, selectedAgent?.id]);

  useEffect(() => {
    try {
      localStorage.setItem(CHAT_MULTI_MODE_KEY, multiMode ? "1" : "0");
      localStorage.setItem(CHAT_TEAM_KEY, JSON.stringify(teamIds));
    } catch {
      // تجاهل عدم توفر التخزين المحلي؛ الاختيار يبقى في الذاكرة
    }
  }, [multiMode, teamIds]);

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
    const answer = item.run?.final_output ?? item.orchestration?.final_output;
    if (!answer) return;
    try {
      await navigator.clipboard.writeText(answer);
      setCopiedId(item.id);
      window.setTimeout(() => setCopiedId((current) => (current === item.id ? null : current)), 1800);
    } catch {
      setCopiedId(null);
    }
  };

  const inspect = (run: Run) => {
    setInspectorTarget({ kind: "run", run });
    setInspectorOpen(true);
  };

  const inspectOrchestration = (run: WorkflowRun) => {
    setInspectorTarget({ kind: "orchestration", run });
    setInspectorOpen(true);
  };

  const applyRunUpdate = (updated: Run) => {
    setMessages((previous) =>
      previous.map((entry) =>
        entry.run && entry.run.id === updated.id ? { ...entry, run: updated } : entry,
      ),
    );
    setInspectorTarget((previous) =>
      previous?.kind === "run" && previous.run.id === updated.id
        ? { kind: "run", run: updated }
        : previous,
    );
  };

  const handleSelectAgent = (agent: Agent) => {
    setTeamIds((previous) => previous.filter((id) => id !== agent.id));
    onSelectAgent(agent);
  };

  const toggleTeamMember = (agentId: string) => {
    if (agentId === selectedAgent?.id) return;
    setTeamIds((previous) =>
      previous.includes(agentId)
        ? previous.filter((id) => id !== agentId)
        : [...previous, agentId],
    );
  };

  const openFilePicker = () => {
    if (pending || uploading || !selectedAgent) return;
    if (attachments.length >= MAX_ATTACHMENTS) {
      setUploadError(`يمكنك إرفاق ${MAX_ATTACHMENTS} ملفات كحد أقصى في الرسالة الواحدة.`);
      return;
    }
    fileInputRef.current?.click();
  };

  const handleFilesChosen = async (fileList: FileList | null) => {
    const files = Array.from(fileList ?? []);
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (!files.length || pending) return;

    setUploadError(null);
    const remaining = MAX_ATTACHMENTS - attachments.length;
    if (remaining <= 0) {
      setUploadError(`يمكنك إرفاق ${MAX_ATTACHMENTS} ملفات كحد أقصى في الرسالة الواحدة.`);
      return;
    }
    const accepted = files.slice(0, remaining);
    const errors: string[] = [];
    if (files.length > accepted.length) {
      errors.push(
        `تم تجاهل ${files.length - accepted.length} ملف/ملفات لتجاوز الحد الأقصى (${MAX_ATTACHMENTS} ملفات).`,
      );
    }

    setUploading(true);
    try {
      for (const file of accepted) {
        if (file.size > MAX_ATTACHMENT_BYTES) {
          errors.push(`«${file.name}»: حجم الملف يتجاوز الحد الأقصى (20 ميجابايت).`);
          continue;
        }
        try {
          const uploaded = await api.uploadAttachment(file);
          setAttachments((previous) =>
            previous.length >= MAX_ATTACHMENTS || previous.some((item) => item.id === uploaded.id)
              ? previous
              : [...previous, uploaded],
          );
        } catch (error) {
          const message =
            error instanceof ApiError
              ? error.message
              : "تعذّر رفع الملف. تحقق من الاتصال ثم أعد المحاولة.";
          errors.push(`«${file.name}»: ${message}`);
        }
      }
    } finally {
      setUploading(false);
      setUploadError(errors.length ? errors.join(" ") : null);
    }
  };

  const removeAttachment = async (attachment: AttachmentInfo) => {
    if (pending || uploading) return;
    setAttachments((previous) => previous.filter((item) => item.id !== attachment.id));
    setUploadError(null);
    try {
      await api.deleteAttachment(attachment.id);
    } catch {
      // قد يكون المرفق مرتبطاً برسالة سبق إرسالها أو حُذف مسبقاً؛ التنظيف المحلي كافٍ.
    }
  };

  const submit = async (
    override?: string,
    options: { attachments?: AttachmentInfo[] } = {},
  ) => {
    const text = (override ?? input).trim();
    const chosen = options.attachments ?? attachments;
    const fromComposer = options.attachments === undefined;
    if ((!text && chosen.length === 0) || pending || uploading || !selectedAgent) return;
    const agent = selectedAgent;
    const useOrchestration = orchestrationActive;
    const teamSnapshot: ChatTeamMember[] = useOrchestration
      ? teamAgents.map((member) => ({
          id: member.id,
          name: member.name,
          icon: member.icon,
          color: member.color,
        }))
      : [];
    const stamp = Date.now();
    const pendingId = `pending-${stamp}`;
    const userItem: ChatItem = {
      id: `user-${stamp}`,
      role: "user",
      content: text,
      attachments: chosen.length ? chosen : undefined,
      createdAt: new Date().toISOString(),
    };
    const assistantItem: ChatItem = {
      id: pendingId,
      role: "assistant",
      task: text,
      attachments: chosen.length ? chosen : undefined,
      pending: true,
      mode: useOrchestration ? "orchestration" : "single",
      team: teamSnapshot.length ? teamSnapshot : undefined,
      agentId: agent.id,
      agentName: agent.name,
      provider: agent.provider,
      model: agent.model,
      icon: agent.icon,
      color: agent.color,
      createdAt: new Date().toISOString(),
    };
    setMessages((previous) => [...previous, userItem, assistantItem]);
    if (fromComposer) {
      setInput("");
      setAttachments([]);
      setUploadError(null);
    }
    setPending(true);
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    try {
      if (useOrchestration) {
        const orchestration = await api.runOrchestration(
          agent.id,
          teamSnapshot.map((member) => member.id),
          text,
          chosen.map((attachment) => attachment.id),
        );
        setMessages((previous) =>
          previous.map((item) =>
            item.id === pendingId
              ? {
                  ...item,
                  pending: false,
                  error: undefined,
                  orchestration,
                  task: orchestration.task,
                  agentName: orchestration.supervisor_name,
                  createdAt: orchestration.created_at,
                }
              : item,
          ),
        );
        setInspectorTarget({ kind: "orchestration", run: orchestration });
        if (typeof window !== "undefined" && window.innerWidth >= 1100) {
          setInspectorOpen(true);
        }
      } else {
        const run = await api.createRun(
          agent.id,
          text,
          chosen.map((attachment) => attachment.id),
        );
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
        setInspectorTarget({ kind: "run", run });
        if (typeof window !== "undefined" && window.innerWidth >= 1100) {
          setInspectorOpen(true);
        }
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
      setInspectorTarget({ kind: "run", run });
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
          setInspectorTarget({ kind: "run", run: latest });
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

  const decideOrchestrationApproval = async (
    runId: number,
    decision: "approve" | "reject",
    note: string,
  ) => {
    if (pending) return;
    setPending(true);
    setMessages((previous) =>
      previous.map((entry) =>
        entry.orchestration?.id === runId
          ? { ...entry, pending: true, approvalError: undefined }
          : entry,
      ),
    );
    try {
      const updated = await api.decideWorkflowApproval(runId, decision, note);
      setMessages((previous) =>
        previous.map((entry) =>
          entry.orchestration?.id === runId
            ? {
                ...entry,
                pending: false,
                approvalError: undefined,
                error: undefined,
                orchestration: updated,
                task: updated.task,
                agentName: updated.supervisor_name,
                createdAt: updated.created_at,
              }
            : entry,
        ),
      );
      setInspectorTarget((previous) =>
        previous?.kind === "orchestration" && previous.run.id === runId
          ? { kind: "orchestration", run: updated }
          : previous,
      );
      void onRunFinished();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر إرسال قرارك إلى الخادم. تحقق من الاتصال ثم أعد المحاولة.";
      if (error instanceof ApiError && error.status === 409) {
        try {
          const latest = await api.workflowRun(runId);
          setMessages((previous) =>
            previous.map((entry) =>
              entry.orchestration?.id === runId
                ? {
                    ...entry,
                    pending: false,
                    error: undefined,
                    approvalError:
                      latest.status === "awaiting_approval"
                        ? "تغيّرت حالة التنسيق (رُبما حُسم القرار من نافذة أخرى). عُرضت أحدث حالة وطلب الموافقة الحالي."
                        : undefined,
                    orchestration: latest,
                    task: latest.task,
                    agentName: latest.supervisor_name,
                    createdAt: latest.created_at,
                  }
                : entry,
            ),
          );
          setInspectorTarget((previous) =>
            previous?.kind === "orchestration" && previous.run.id === runId
              ? { kind: "orchestration", run: latest }
              : previous,
          );
          void onRunFinished();
          return;
        } catch {
          // نعرض رسالة الخطأ الأصلية أدناه.
        }
      }
      setMessages((previous) =>
        previous.map((entry) =>
          entry.orchestration?.id === runId
            ? { ...entry, pending: false, approvalError: message }
            : entry,
        ),
      );
    } finally {
      setPending(false);
    }
  };

  const resumeOrchestration = async (runId: number) => {
    if (pending) return;
    setPending(true);
    setMessages((previous) =>
      previous.map((entry) =>
        entry.orchestration?.id === runId
          ? { ...entry, pending: true, approvalError: undefined }
          : entry,
      ),
    );
    try {
      const updated = await api.resumeWorkflowRun(runId);
      setMessages((previous) =>
        previous.map((entry) =>
          entry.orchestration?.id === runId
            ? {
                ...entry,
                pending: false,
                approvalError: undefined,
                error: undefined,
                orchestration: updated,
                task: updated.task,
                agentName: updated.supervisor_name,
                createdAt: updated.created_at,
              }
            : entry,
        ),
      );
      setInspectorTarget((previous) =>
        previous?.kind === "orchestration" && previous.run.id === runId
          ? { kind: "orchestration", run: updated }
          : previous,
      );
      void onRunFinished();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر استئناف التنسيق. تحقق من الاتصال ثم أعد المحاولة.";
      setMessages((previous) =>
        previous.map((entry) =>
          entry.orchestration?.id === runId
            ? { ...entry, pending: false, approvalError: message }
            : entry,
        ),
      );
    } finally {
      setPending(false);
    }
  };

  const retry = (item: ChatItem) => {
    const hasAttachments = Boolean(item.attachments?.length);
    if ((!item.task && !hasAttachments) || pending || uploading) return;
    setMessages((previous) => {
      const index = previous.findIndex((entry) => entry.id === item.id);
      return previous.filter((entry, entryIndex) => {
        if (entry.id === item.id) return false;
        const before = previous[entryIndex + 1];
        return !(entryIndex === index - 1 && before?.id === item.id && entry.role === "user");
      });
    });
    void submit(item.task ?? "", { attachments: item.attachments ?? [] });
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
            onSelect={handleSelectAgent}
            onManage={onManageAgents}
            multiMode={multiMode}
            onToggleMultiMode={setMultiMode}
            selectedMemberIds={teamIds}
            onToggleMember={toggleTeamMember}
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
                      {orchestrationActive
                        ? `منسّق الفريق: ${selectedAgent.name}`
                        : `الوكيل المحدد: ${selectedAgent.name}`}
                    </p>
                    <h1>
                      {orchestrationActive
                        ? "ما الهدف الذي سيعمل عليه الفريق؟"
                        : "كيف يمكنني مساعدتك اليوم؟"}
                    </h1>
                    <p className="hero-sub">
                      {orchestrationActive
                        ? `سيوزّع ${selectedAgent.name} المهمة على ${teamAgents
                            .map((member) => member.name)
                            .join("، ")} ثم يجمع نتائجهم في إجابة نهائية منسّقة.`
                        : selectedAgent.description ||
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
                            disabled={pending || uploading}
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
                      الأدوات المصرّح بها ل{orchestrationActive ? "لمنسّق" : "هذا الوكيل"}:{" "}
                      {selectedTools.length
                        ? selectedTools.map((tool) => tool.title).join("، ")
                        : "لا توجد أدوات مفعّلة بعد"}
                    </p>
                    {orchestrationActive && (
                      <p className="hero-footnote hero-footnote-team">
                        <Users size={13} />
                        الفريق المشارك:{" "}
                        {teamAgents.map((member) => member.name).join("، ")}
                      </p>
                    )}
                  </>
                ) : (
                  <div className="chat-empty no-agent">
                    <span className="inspector-empty-icon">
                      <Sparkles size={26} />
                    </span>
                    <h1>ابدأ بإنشاء وكيلك الأول</h1>
                    <p className="hero-sub">
                      أنشئ وكيلاً وحدّد تعليماته ونموذجه وأدواته، ثم عُد لتشغيله.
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
                          {item.attachments && item.attachments.length > 0 && (
                            <div className="user-attachments" aria-label="الملفات المرفقة مع الرسالة">
                              {item.attachments.map((attachment) => (
                                <span
                                  key={attachment.id}
                                  className="user-attachment-chip"
                                  title={`${attachment.filename} — ${attachmentMeta(attachment)}`}
                                >
                                  {attachment.kind === "image" ? (
                                    <img
                                      className="attachment-thumb"
                                      src={api.attachmentImageUrl(attachment.id)}
                                      alt=""
                                      loading="lazy"
                                    />
                                  ) : (
                                    <FileText size={13} />
                                  )}
                                  <span>{attachment.filename}</span>
                                </span>
                              ))}
                            </div>
                          )}
                          {item.content && <span className="user-bubble-text">{item.content}</span>}
                        </div>
                      </div>
                    );
                  }

                  const run = item.run;
                  const orchestration = item.orchestration;
                  const providerId = run?.provider ?? item.provider ?? "demo";
                  const orchestrationTeamCount =
                    item.team?.length ??
                    new Set((orchestration?.plan ?? []).map((step) => step.agent_id)).size;
                  return (
                    <div key={item.id} className="message-row assistant-row">
                      <AgentAvatar
                        icon={item.icon ?? "sparkles"}
                        color={item.color ?? "teal"}
                        size={34}
                      />
                      <div className="assistant-main">
                        <div className="assistant-head">
                          <strong>
                            {run?.agent_name ?? orchestration?.supervisor_name ?? item.agentName ?? "وكيل"}
                          </strong>
                          {(item.mode === "orchestration" || orchestration) && (
                            <span
                              className="chat-orchestration-chip"
                              title="مهمة تنسيق متعددة الوكلاء: الوكيل النشط منسّق والفريق ينفّذ المهام الفرعية"
                            >
                              <Workflow size={12} />
                              تنسيق متعدد الوكلاء
                            </span>
                          )}
                          <span className="assistant-model">
                            {providerTitle(providers, providerId)}
                            <code dir="ltr">{run?.model ?? item.model}</code>
                          </span>
                          <span
                            className="assistant-time"
                            title={formatDateTime(
                              run?.created_at ?? orchestration?.created_at ?? item.createdAt,
                            )}
                          >
                            {relativeTime(
                              run?.created_at ?? orchestration?.created_at ?? item.createdAt,
                            )}
                          </span>
                          {(run?.final_output || orchestration?.final_output) && (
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

                        {item.team && item.team.length > 0 && (
                          <div className="assistant-orchestration-team">
                            <span className="assistant-orchestration-role">
                              <Crown size={12} /> المنسّق:{" "}
                              {orchestration?.supervisor_name ?? item.agentName ?? "وكيل"}
                            </span>
                            <span className="assistant-orchestration-members">
                              <Users size={12} /> الفريق:{" "}
                              {item.team.map((member) => member.name).join("، ")}
                            </span>
                          </div>
                        )}

                        {item.pending && (
                          <div className="thinking" role="status" aria-live="polite">
                            <span className="thinking-dots" aria-hidden="true">
                              <i />
                              <i />
                              <i />
                            </span>
                            <span>
                              {run?.status === "awaiting_approval" ||
                              orchestration?.status === "awaiting_approval"
                                ? "جارٍ إرسال قرارك واستئناف تنفيذ المهمة…"
                                : item.mode === "orchestration"
                                  ? "جارٍ توزيع المهمة على الفريق وتنسيق النتائج…"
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
                            <RunSummaryBar
                              run={run}
                              onInspect={() => inspect(run)}
                              onRunUpdated={applyRunUpdate}
                            />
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
                            <RunSummaryBar
                              run={run}
                              onInspect={() => inspect(run)}
                              onRunUpdated={applyRunUpdate}
                            />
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
                            <RunSummaryBar
                              run={run}
                              onInspect={() => inspect(run)}
                              onRunUpdated={applyRunUpdate}
                            />
                          </>
                        )}

                        {!item.pending && !run && orchestration && orchestration.status === "completed" && (
                          <>
                            <MarkdownContent content={orchestration.final_output} />
                            <div className="run-bar orchestration-bar">
                              <StatusPill status={orchestration.status} small />
                              <span className="run-bar-stat" title="الوكلاء المشاركون والمهام الموزّعة">
                                <Users size={13} /> {formatNumber(orchestrationTeamCount + 1)} وكلاء ·{" "}
                                {formatNumber(orchestration.total_steps)} مهام
                              </span>
                              <span className="run-bar-stat" title="استدعاءات الأدوات">
                                <Wrench size={13} /> {formatNumber(orchestration.tool_calls)} أدوات
                              </span>
                              <span className="run-bar-stat" title="استدعاءات النماذج اللغوية">
                                <Brain size={13} /> {formatNumber(orchestration.llm_calls)} استدعاءات
                              </span>
                              <span className="run-bar-stat" title="مجموع رموز الإدخال والإخراج">
                                <Hash size={13} />{" "}
                                {formatNumber(orchestration.input_tokens + orchestration.output_tokens)} رمز
                              </span>
                              <span className="run-bar-stat" title="زمن التنفيذ الكلي">
                                <Clock size={13} /> {formatDuration(orchestration.duration_ms)}
                              </span>
                              <button
                                type="button"
                                className="trace-btn"
                                onClick={() => inspectOrchestration(orchestration)}
                              >
                                <Workflow size={14} />
                                أثر التنسيق
                              </button>
                            </div>
                          </>
                        )}

                        {!item.pending &&
                          !run &&
                          orchestration &&
                          orchestration.status === "awaiting_approval" && (
                            <>
                              {orchestration.pending_approval ? (
                                <ApprovalCard
                                  key={`${orchestration.id}-${orchestration.pending_approval.tool_call_id}-${orchestration.pending_run_id ?? ""}`}
                                  approval={orchestration.pending_approval}
                                  busy={pending}
                                  error={item.approvalError}
                                  onApprove={(note) =>
                                    decideOrchestrationApproval(orchestration.id, "approve", note)
                                  }
                                  onReject={(note) =>
                                    decideOrchestrationApproval(orchestration.id, "reject", note)
                                  }
                                />
                              ) : (
                                <>
                                  <div className="run-truncated-note" role="status">
                                    <Clock size={17} />
                                    <div>
                                      <strong>التنسيق بانتظار موافقة بشرية</strong>
                                      <p>
                                        بعد صدور قرارك يستأنف التنسيق من آخر نقطة حفظ دون إعادة
                                        المهام المكتملة.
                                      </p>
                                    </div>
                                  </div>
                                  {item.approvalError && (
                                    <p className="orchestration-action-error" role="alert">
                                      <AlertTriangle size={13} /> {item.approvalError}
                                    </p>
                                  )}
                                  <div className="orchestration-actions">
                                    <button
                                      type="button"
                                      className="btn btn-ghost btn-small"
                                      onClick={() => void resumeOrchestration(orchestration.id)}
                                      disabled={pending}
                                    >
                                      <RotateCcw size={14} /> متابعة التنسيق
                                    </button>
                                  </div>
                                </>
                              )}
                              <div className="run-bar orchestration-bar">
                                <StatusPill status={orchestration.status} small />
                                <span className="run-bar-stat">
                                  <Users size={13} /> {formatNumber(orchestrationTeamCount + 1)} وكلاء ·{" "}
                                  {formatNumber(orchestration.completed_steps)}/
                                  {formatNumber(orchestration.total_steps)} مهام
                                </span>
                                <button
                                  type="button"
                                  className="trace-btn"
                                  onClick={() => inspectOrchestration(orchestration)}
                                >
                                  <Workflow size={14} />
                                  أثر التنسيق
                                </button>
                              </div>
                            </>
                          )}

                        {!item.pending &&
                          !run &&
                          orchestration &&
                          orchestration.status !== "completed" &&
                          orchestration.status !== "awaiting_approval" && (
                            <>
                              <div className="run-error-card" role="alert">
                                <AlertCircle size={18} />
                                <div>
                                  <strong>لم يكتمل التنسيق</strong>
                                  <p>
                                    {orchestration.error ||
                                      "حدث خطأ أثناء التنسيق. راجع أثر التنسيق لمعرفة التفاصيل."}
                                  </p>
                                  {item.approvalError && <p>{item.approvalError}</p>}
                                  {orchestration.resumable && (
                                    <button
                                      type="button"
                                      className="btn btn-ghost btn-small"
                                      onClick={() => void resumeOrchestration(orchestration.id)}
                                      disabled={pending}
                                    >
                                      <RotateCcw size={14} /> استئناف من نقطة الحفظ
                                    </button>
                                  )}
                                </div>
                              </div>
                              <div className="run-bar orchestration-bar is-failed">
                                <StatusPill status={orchestration.status} small />
                                <span className="run-bar-stat">
                                  <Users size={13} /> {formatNumber(orchestrationTeamCount + 1)} وكلاء ·{" "}
                                  {formatNumber(orchestration.completed_steps)}/
                                  {formatNumber(orchestration.total_steps)} مهام
                                </span>
                                <button
                                  type="button"
                                  className="trace-btn"
                                  onClick={() => inspectOrchestration(orchestration)}
                                >
                                  <Workflow size={14} />
                                  أثر التنسيق
                                </button>
                              </div>
                            </>
                          )}

                        {!item.pending && !run && !orchestration && item.error && (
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
            {orchestrationActive && selectedAgent && (
              <div className="composer-team-strip" aria-label="فريق التنسيق متعدد الوكلاء">
                <span className="team-strip-title">
                  <Workflow size={13} /> تنسيق متعدد الوكلاء
                </span>
                <span className="team-strip-person is-orchestrator">
                  <AgentAvatar icon={selectedAgent.icon} color={selectedAgent.color} size={20} />
                  {selectedAgent.name}
                  <small>
                    <Crown size={10} /> المنسّق
                  </small>
                </span>
                {teamAgents.map((member) => (
                  <span key={member.id} className="team-strip-person">
                    <AgentAvatar icon={member.icon} color={member.color} size={20} />
                    {member.name}
                  </span>
                ))}
              </div>
            )}
            <div className={`composer ${pending ? "is-pending" : ""}`}>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="composer-file-input"
                onChange={(event) => void handleFilesChosen(event.target.files)}
                aria-label="اختيار ملفات لإرفاقها بالمحادثة"
                tabIndex={-1}
              />
              {(attachments.length > 0 || uploading || uploadError) && (
                <div className="composer-attachments" aria-live="polite">
                  {attachments.map((attachment) => (
                    <span
                      key={attachment.id}
                      className="attachment-chip"
                      title={`${attachment.filename} — ${attachmentMeta(attachment)}`}
                    >
                      {attachment.kind === "image" ? (
                        <img
                          className="attachment-thumb"
                          src={api.attachmentImageUrl(attachment.id)}
                          alt=""
                          loading="lazy"
                        />
                      ) : (
                        <FileText size={13} />
                      )}
                      <span className="attachment-chip-name">{attachment.filename}</span>
                      <span className="attachment-chip-meta">{attachmentMeta(attachment)}</span>
                      <button
                        type="button"
                        className="attachment-chip-remove"
                        onClick={() => void removeAttachment(attachment)}
                        disabled={pending || uploading}
                        aria-label={`إزالة المرفق ${attachment.filename}`}
                        title="إزالة المرفق"
                      >
                        <X size={12} />
                      </button>
                    </span>
                  ))}
                  {uploading && (
                    <span className="attachment-uploading" role="status">
                      <Loader2 size={13} className="spin" />
                      جارٍ رفع المرفق وتجهيزه…
                    </span>
                  )}
                  {uploadError && (
                    <span className="attachment-error" role="alert">
                      <AlertCircle size={13} />
                      {uploadError}
                    </span>
                  )}
                </div>
              )}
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
                      : uploading
                        ? "جارٍ رفع الملفات…"
                        : attachments.length > 0
                          ? "اكتب سؤالك عن المرفقات، أو أرسل بدون نص لتلخيصها…"
                          : orchestrationActive
                            ? "اكتب هدف التنسيق الذي سيعمل عليه الفريق…"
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
                    onClick={openFilePicker}
                    disabled={
                      !selectedAgent ||
                      pending ||
                      uploading ||
                      attachments.length >= MAX_ATTACHMENTS
                    }
                    title={
                      !selectedAgent
                        ? "أنشئ وكيلاً أولاً لإرفاق الملفات"
                        : pending
                          ? "انتظر انتهاء المهمة الحالية"
                          : uploading
                            ? "جارٍ رفع الملفات…"
                            : attachments.length >= MAX_ATTACHMENTS
                              ? `بلغت الحد الأقصى (${MAX_ATTACHMENTS} ملفات)`
                              : "إرفاق ملفات أو صور (PNG/JPEG/WebP/GIF، PDF، Word، Excel، PowerPoint، نصوص، CSV، JSON وغيرها)"
                    }
                    aria-label="إرفاق ملفات للمحادثة"
                  >
                    {uploading ? <Loader2 size={17} className="spin" /> : <Paperclip size={17} />}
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
                  disabled={
                    pending ||
                    uploading ||
                    !selectedAgent ||
                    (!input.trim() && attachments.length === 0)
                  }
                  aria-label="إرسال المهمة"
                  title="إرسال المهمة (مفتاح Enter)"
                >
                  {pending ? <Loader2 size={18} className="spin" /> : <ArrowUp size={19} />}
                </button>
              </div>
            </div>
            <p className="composer-hint">
              {orchestrationActive
                ? "سيوزّع المنسّق المهمة على الفريق ثم يجمع النتائج في إجابة نهائية."
                : selectedAgent?.provider === "demo"
                  ? "وضع تجريبي محلي."
                  : "قد يخطئ الوكيل؛ تحقّق من المعلومات المهمة."}{" "}
              <span>
                <kbd>Enter</kbd> للإرسال، و<kbd>Shift</kbd>+<kbd>Enter</kbd> لسطر جديد
              </span>
              <span>
                حتى {MAX_ATTACHMENTS} مرفقات · 20 م.ب لكل مرفق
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
              {inspectorTarget?.kind === "orchestration" ? (
                <OrchestrationInspector
                  run={inspectorTarget.run}
                  agents={agents}
                  variant="panel"
                  onClose={() => setInspectorOpen(false)}
                  onDecideApproval={decideOrchestrationApproval}
                  approvalBusy={pending}
                  approvalError={
                    messages.find(
                      (entry) => entry.orchestration?.id === inspectorTarget.run.id,
                    )?.approvalError ?? ""
                  }
                  onResume={resumeOrchestration}
                  resumeBusy={pending}
                  onOpenRun={(runId) => {
                    void api
                      .run(runId)
                      .then((run) => {
                        setInspectorTarget({ kind: "run", run });
                      })
                      .catch(() => {
                        // يبقى أثر التنسيق معروضاً إن تعذّر جلب تفاصيل الوكيل الفرعي.
                      });
                  }}
                />
              ) : (
                <RunInspector
                  run={inspectorTarget?.kind === "run" ? inspectorTarget.run : null}
                  providers={providers}
                  tools={tools}
                  skills={skills}
                  onClose={() => setInspectorOpen(false)}
                  onRunUpdated={applyRunUpdate}
                />
              )}
            </aside>
          </>
        )}
      </div>
    </section>
  );
}
