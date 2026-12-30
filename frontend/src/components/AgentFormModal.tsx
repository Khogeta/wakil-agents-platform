import { useEffect, useState, type CSSProperties } from "react";
import {
  AlertTriangle,
  Calculator,
  Camera,
  Check,
  ChevronDown,
  Database,
  FilePlus,
  FileSearch,
  FileText,
  Globe,
  Info,
  KeyRound,
  Loader2,
  Lock,
  Plug,
  Puzzle,
  ShieldCheck,
  Sparkles,
  SquarePen,
  Wrench,
  X,
} from "lucide-react";
import type {
  Agent,
  AgentColor,
  AgentIconName,
  AgentPayload,
  Provider,
  SkillInfo,
  ToolInfo,
} from "../types";
import { api, ApiError } from "../lib/api";
import { agentColorVars, formatNumber, toolTitle } from "../lib/format";
import {
  groupToolCollections,
  isExternalTool,
  riskTone,
  safeDomId,
  toolCountLabel,
  type ExternalToolGroup,
} from "../lib/tools";
import {
  AGENT_COLOR_OPTIONS,
  AGENT_ICON_OPTIONS,
  AgentAvatar,
} from "./AgentAvatar";
import { MarkdownContent } from "./MarkdownContent";

interface AgentFormModalProps {
  open: boolean;
  agent: Agent | null;
  providers: Provider[];
  tools: ToolInfo[];
  skills: SkillInfo[];
  onClose: () => void;
  onSaved: (agent: Agent, mode: "create" | "edit") => void;
  onManageProviders?: () => void;
}

const EMPTY_FORM: AgentPayload = {
  name: "",
  description: "",
  instructions: "",
  provider: "demo",
  model: "demo-agent",
  tools: ["file_reader"],
  skills: [],
  max_steps: 6,
  unlimited_steps: false,
  max_output_tokens: 0,
  memory_enabled: true,
  memory_window: 3,
  unlimited_memory: false,
  color: "teal",
  icon: "sparkles",
};

const TEMPLATES: {
  key: string;
  label: string;
  hint: string;
  data: Partial<AgentPayload>;
}[] = [
  {
    key: "research",
    label: "باحث",
    hint: "ملخصات موثقة من ملفات المعرفة",
    data: {
      name: "محلّل الأبحاث",
      description: "يبحث في ملفات المعرفة المصرّح بها ويستخرج ملخصات موثقة بالمصدر.",
      instructions:
        "أنت محلل أبحاث دقيق يعمل باللغة العربية.\n- اقرأ ملفات المعرفة المصرّح بها واستخرج المعلومات المرتبطة بسؤال المستخدم فقط.\n- انقل الأرقام والشروط كما وردت حرفياً دون تخمين.\n- ابدأ بخلاصة قصيرة ثم اعرض التفاصيل، واذكر اسم الملف المصدر.",
      tools: ["file_reader"],
      skills: ["research_citation", "executive_summary"],
      max_steps: 4,
      color: "teal",
      icon: "search",
    },
  },
  {
    key: "documents",
    label: "باحث مستندات",
    hint: "إجابات موثقة من المستندات المرفوعة",
    data: {
      name: "الباحث في المستندات",
      description: "يبحث دلالياً في المستندات المرفوعة (PDF و CSV) ويجيب بمراجع موثقة.",
      instructions:
        "أنت باحث دقيق يعمل باللغة العربية.\n- استخدم أداة البحث في المستندات المرفوعة للإجابة عن سؤال المستخدم.\n- اعتمد فقط على المقاطع المسترجعة ولا تختلق معلومات أو مصادر.\n- أرفق رقم المرجع بين قوسين مربعين مثل [1] بعد كل معلومة مستشهد بها.\n- اختم الإجابة بقائمة «المصادر» بأسماء الملفات ومواضع المقاطع.\n- إذا لم تُرجع الأداة نتائج مطابقة فصرّح بذلك بوضوح.",
      tools: ["document_search"],
      skills: ["executive_summary"],
      max_steps: 5,
      color: "sky",
      icon: "file-text",
    },
  },
  {
    key: "analyst",
    label: "محلّل بيانات",
    hint: "استعلامات قراءة فقط وحسابات",
    data: {
      name: "محلّل البيانات",
      description: "يستعلم من بيانات المبيعات والعملاء والموظفين ويجري الحسابات ويتحقق منها.",
      instructions:
        "أنت محلل بيانات منهجي يعمل باللغة العربية.\n- استخدم أداة قاعدة البيانات لاستخراج البيانات الفعلية، ولا تفترض أرقاماً من عندك.\n- استخدم الآلة الحاسبة للعمليات والنسب وتحقّق من النتيجة.\n- ابدأ بأهم النتائج ثم اعرض جدولاً يدعمها واذكر المصدر.",
      tools: ["database_lookup", "calculator"],
      skills: ["data_storytelling", "calculation_check"],
      max_steps: 6,
      color: "amber",
      icon: "bar-chart",
    },
  },
  {
    key: "reporter",
    label: "مُعدّ تقارير",
    hint: "تقارير تنفيذية من البيانات والملفات",
    data: {
      name: "مُعدّ التقارير",
      description: "يصوغ تقارير تنفيذية منظمة تجمع بين بيانات المبيعات وملفات المعرفة.",
      instructions:
        "أنت معدّ تقارير تنفيذية محترف تكتب باللغة العربية.\n- ابدأ بملخص تنفيذي من ثلاث نقاط كحد أقصى.\n- اعرض النتائج الرئيسية ثم التوصيات مرتبة حسب الأولوية.\n- اربط كل رقم بالمصدر الذي حصلت عليه منه.",
      tools: ["database_lookup", "file_reader"],
      skills: ["executive_summary", "research_citation", "data_storytelling"],
      max_steps: 6,
      color: "violet",
      icon: "file-text",
    },
  },
];

const MODEL_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,119}$/;
const REASONING_MODEL_PATTERN =
  /(reasoner|reasoning|thinking|qwq|(?:^|[\/:_.-])(?:o1|o3|o4|r1)(?:$|[\/:_.-]))/i;

function estimatedOutputLimit(provider: Provider | undefined, model: string): number {
  if (!provider) return 0;
  const exact = provider.output_limits?.[model];
  if (exact !== undefined) return exact;
  if (provider.is_demo) return 0;
  return REASONING_MODEL_PATTERN.test(model) ? 8192 : 4096;
}

const TOOL_ICONS: Record<string, typeof Calculator> = {
  calculator: Calculator,
  database_lookup: Database,
  file_reader: FileText,
  file_create: FilePlus,
  file_edit: SquarePen,
  document_search: FileSearch,
  screen_capture: Camera,
  web_browse: Globe,
};

export function AgentFormModal({
  open,
  agent,
  providers,
  tools,
  skills,
  onClose,
  onSaved,
  onManageProviders,
}: AgentFormModalProps) {
  const [form, setForm] = useState<AgentPayload>(EMPTY_FORM);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [openToolGroups, setOpenToolGroups] = useState<Record<string, boolean>>({});
  const isEdit = Boolean(agent);

  useEffect(() => {
    if (!open) return;
    setOpenToolGroups({});
  }, [open, agent?.id]);

  useEffect(() => {
    if (!open) return;
    if (agent) {
      setForm({
        name: agent.name,
        description: agent.description,
        instructions: agent.instructions,
        provider: agent.provider,
        model: agent.model,
        tools: [...agent.tools],
        skills: [...(agent.skills ?? [])],
        max_steps: agent.max_steps,
        unlimited_steps: Boolean(agent.unlimited_steps),
        max_output_tokens: agent.max_output_tokens ?? 0,
        memory_enabled: agent.memory_enabled,
        memory_window: agent.memory_window,
        unlimited_memory: Boolean(agent.unlimited_memory),
        color: agent.color,
        icon: agent.icon,
      });
    } else {
      const demo = providers.find((provider) => provider.is_demo);
      setForm({
        ...EMPTY_FORM,
        provider: demo?.id ?? "demo",
        model: demo?.models[0] ?? "demo-agent",
      });
    }
    setError("");
    setSaving(false);
  }, [open, agent, providers]);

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

  const selectedProvider = providers.find((provider) => provider.id === form.provider);
  const selectedOutputLimit = estimatedOutputLimit(selectedProvider, form.model);
  const effectiveOutputLimit = form.max_output_tokens > 0 ? form.max_output_tokens : selectedOutputLimit;
  const palette = agentColorVars(form.color);

  const set = <K extends keyof AgentPayload>(key: K, value: AgentPayload[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
    setError("");
  };

  const applyTemplate = (data: Partial<AgentPayload>) => {
    const next: Partial<AgentPayload> = { ...data };
    if (next.skills) {
      const known = new Set(skills.map((skill) => skill.id));
      next.skills = next.skills.filter((skillId) => known.has(skillId));
    }
    setForm((previous) => ({ ...previous, ...next }));
    setError("");
  };

  const changeProvider = (providerId: string) => {
    const provider = providers.find((item) => item.id === providerId);
    if (!provider) return;
    setForm((previous) => ({
      ...previous,
      provider: provider.id,
      model: provider.models[0] ?? previous.model,
    }));
    setError("");
  };

  const toggleTool = (name: string) => {
    setForm((previous) => {
      const nextTools = previous.tools.includes(name)
        ? previous.tools.filter((tool) => tool !== name)
        : [...previous.tools, name];
      const allowed = new Set(nextTools);
      // إلغاء تفعيل أداة يُزيل تلقائياً أي مهارة مركّبة تتطلبها حفاظاً على فحص الصلاحيات.
      const nextSkills = previous.skills.filter((skillId) => {
        const skill = skills.find((item) => item.id === skillId);
        return !skill || skill.required_tools.every((tool) => allowed.has(tool));
      });
      return { ...previous, tools: nextTools, skills: nextSkills };
    });
    setError("");
  };

  const toggleSkill = (skill: SkillInfo) => {
    const permitted = skill.required_tools.every((tool) => form.tools.includes(tool));
    if (!permitted) return;
    setForm((previous) => ({
      ...previous,
      skills: previous.skills.includes(skill.id)
        ? previous.skills.filter((item) => item !== skill.id)
        : [...previous.skills, skill.id],
    }));
    setError("");
  };

  const submit = async () => {
    const name = form.name.trim();
    const instructions = form.instructions.trim();
    const model = form.model.trim();
    if (name.length < 2) {
      setError("اسم الوكيل مطلوب، ويجب ألا يقل عن حرفين.");
      return;
    }
    if (!model) {
      setError("اختر نموذجاً لغوياً للوكيل أو اكتب اسمه.");
      return;
    }
    if (!MODEL_NAME_PATTERN.test(model)) {
      setError(
        "اسم النموذج غير صالح. أدخل اسم النموذج كما يقدّمه المزوّد دون مسافات (أحرف لاتينية وأرقام ورموز . _ : / @ + - بحد أقصى 120 حرفاً).",
      );
      return;
    }
    const payload: AgentPayload = {
      ...form,
      name,
      model,
      description: form.description.trim(),
      instructions,
      memory_window: form.memory_enabled ? Math.max(1, form.memory_window) : form.memory_window,
    };
    setSaving(true);
    setError("");
    try {
      const saved = agent
        ? await api.updateAgent(agent.id, payload)
        : await api.createAgent(payload);
      onSaved(saved, agent ? "edit" : "create");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "تعذّر حفظ الوكيل. حاول مرة أخرى.");
    } finally {
      setSaving(false);
    }
  };

  const toolCollections = groupToolCollections(tools);

  const toggleToolGroup = (key: string) => {
    setOpenToolGroups((previous) => ({ ...previous, [key]: !previous[key] }));
  };

  const renderToolOption = (tool: ToolInfo) => {
    const isExternal = isExternalTool(tool);
    const Icon = TOOL_ICONS[tool.name] ?? (isExternal ? Plug : Wrench);
    const checked = form.tools.includes(tool.name);
    return (
      <button
        key={tool.name}
        type="button"
        role="checkbox"
        aria-checked={checked}
        className={`tool-option ${checked ? "is-checked" : ""}`}
        onClick={() => toggleTool(tool.name)}
      >
        <span className="tool-option-icon">
          <Icon size={19} />
        </span>
        <span className="tool-option-body">
          <span className="tool-option-title">
            {tool.title_ar}
            <code dir="ltr">{tool.name}</code>
          </span>
          <span className="tool-option-desc">{tool.description_ar}</span>
          <span className="tool-option-meta">
            <ShieldCheck size={13} /> {tool.permission_ar}
          </span>
          {isExternal ? (
            <span className={`tool-option-source ${tool.requires_approval ? "is-approval" : ""}`}>
              <Plug size={12} />
              {tool.source === "mcp" ? "MCP" : "REST"}
              {tool.integration_name ? ` · ${tool.integration_name}` : ""}
              {tool.requires_approval
                ? " · تتطلب موافقة بشرية قبل كل استدعاء"
                : " · تنفيذ مباشر"}
            </span>
          ) : tool.requires_approval ? (
            <span className="tool-option-source is-approval">
              <ShieldCheck size={12} />
              أداة كتابة محلية · تتطلب موافقة بشرية قبل كل استدعاء
            </span>
          ) : null}
          {!tool.requires_approval && riskTone(tool.risk_ar) !== "low" && (
            <span
              className={`tool-option-source is-risk risk-${riskTone(tool.risk_ar)}`}
              role="note"
              title={tool.risk_ar}
            >
              <AlertTriangle size={12} />
              تنبيه عند التفعيل: {tool.risk_ar}
            </span>
          )}
        </span>
        <span className={`toggle-check ${checked ? "is-on" : ""}`} aria-hidden="true">
          {checked && <span />}
        </span>
      </button>
    );
  };

  const renderToolGroup = (group: ExternalToolGroup) => {
    const open = Boolean(openToolGroups[group.key]);
    const selectedCount = group.tools.filter((tool) => form.tools.includes(tool.name)).length;
    const GroupIcon = group.kind === "rest" ? Globe : Plug;
    const kindLabel = group.kind === "rest" ? "REST" : "MCP";
    const bodyId = safeDomId("agent-tool-group", group.key);
    return (
      <div key={group.key} className={`tool-option-group kind-${group.kind} ${open ? "is-open" : ""}`}>
        <button
          type="button"
          className="tool-option-group-toggle"
          onClick={() => toggleToolGroup(group.key)}
          aria-expanded={open}
          aria-controls={bodyId}
        >
          <span className="tool-option-group-icon">
            <GroupIcon size={19} />
          </span>
          <span className="tool-option-group-copy">
            <span className="tool-option-group-title">
              {group.title}
              <span className="tool-option-group-kind">{kindLabel}</span>
            </span>
            <span className={`tool-option-group-meta ${selectedCount > 0 ? "has-active" : ""}`}>
              <span>{toolCountLabel(group.tools.length)}</span>
              <span aria-hidden="true">·</span>
              <span>
                {selectedCount > 0
                  ? `${formatNumber(selectedCount)} مفعّلة`
                  : "لم يُفعّل منها شيء"}
              </span>
            </span>
          </span>
          <span className="tool-option-group-chevron" aria-hidden="true">
            <ChevronDown size={17} />
          </span>
        </button>
        {open && (
          <div id={bodyId} className="tool-option-group-list">
            {group.tools.map(renderToolOption)}
          </div>
        )}
      </div>
    );
  };

  return (
    <div
      className="modal-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div className="modal agent-modal" role="dialog" aria-modal="true" aria-labelledby="agent-modal-title">
        <div className="modal-head">
          <div className="modal-head-title">
            <span className="modal-icon" style={{ background: palette.soft, color: palette.color }}>
              <Sparkles size={19} />
            </span>
            <div>
              <h2 id="agent-modal-title">{isEdit ? "تعديل إعدادات الوكيل" : "إنشاء وكيل جديد"}</h2>
            </div>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} disabled={saving} aria-label="إغلاق النافذة">
            <X size={19} />
          </button>
        </div>

        <div className="modal-body">
          {!isEdit && (
            <div className="template-row">
              <span className="template-label">
                <Sparkles size={14} /> ابدأ من قالب سريع
              </span>
              <div className="template-chips">
                {TEMPLATES.map((template) => (
                  <button
                    key={template.key}
                    type="button"
                    className="template-chip"
                    onClick={() => applyTemplate(template.data)}
                    title={template.hint}
                  >
                    {template.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">1</span>
              <div>
                <h3>هوية الوكيل</h3>
              </div>
            </div>
            <div className="field-grid">
              <div className="field">
                <label htmlFor="agent-name">اسم الوكيل</label>
                <input
                  id="agent-name"
                  className="text-input"
                  value={form.name}
                  onChange={(event) => set("name", event.target.value)}
                  placeholder="مثال: مساعد خدمة العملاء"
                  maxLength={60}
                  autoFocus
                />
                <span className="field-hint">{form.name.length}/60</span>
              </div>
              <div className="field">
                <label htmlFor="agent-desc">الوصف (اختياري)</label>
                <input
                  id="agent-desc"
                  className="text-input"
                  value={form.description}
                  onChange={(event) => set("description", event.target.value)}
                  placeholder="ماذا يفعل هذا الوكيل؟"
                  maxLength={240}
                />
              </div>
            </div>
            <div className="appearance-row">
              <div className="appearance-group">
                <span className="mini-label">الأيقونة</span>
                <div className="icon-picker">
                  {AGENT_ICON_OPTIONS.map((option) => (
                    <button
                      key={option.name}
                      type="button"
                      className={`icon-choice ${form.icon === option.name ? "is-active" : ""}`}
                      onClick={() => set("icon", option.name as AgentIconName)}
                      title={option.label}
                      aria-label={`أيقونة ${option.label}`}
                      aria-pressed={form.icon === option.name}
                    >
                      <AgentAvatar icon={option.name} color={form.color} size={28} />
                    </button>
                  ))}
                </div>
              </div>
              <div className="appearance-group">
                <span className="mini-label">اللون</span>
                <div className="color-picker">
                  {AGENT_COLOR_OPTIONS.map((option) => {
                    const swatch = agentColorVars(option.name as AgentColor);
                    return (
                      <button
                        key={option.name}
                        type="button"
                        className={`color-choice ${form.color === option.name ? "is-active" : ""}`}
                        style={{ "--swatch": swatch.color, "--swatch-soft": swatch.soft } as CSSProperties}
                        onClick={() => set("color", option.name as AgentColor)}
                        title={option.label}
                        aria-label={`لون ${option.label}`}
                        aria-pressed={form.color === option.name}
                      />
                    );
                  })}
                </div>
              </div>
            </div>
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">2</span>
              <div>
                <h3>التعليمات والنظام</h3>
              </div>
            </div>
            <div className="field">
              <label htmlFor="agent-instructions">تعليمات النظام (اختيارية)</label>
              <textarea
                id="agent-instructions"
                className="text-area"
                rows={6}
                value={form.instructions}
                onChange={(event) => set("instructions", event.target.value)}
                placeholder="اتركها فارغة لاستخدام التوجيه العام العربي من «وكيل»، أو أضف تعليمات مخصصة مثل: أنت وكيل متخصص في… ابدأ دائماً بـ…"
                maxLength={8000}
              />
              <span className="field-hint instructions-optional-hint">
                إذا تُركت فارغة يستخدم الوكيل توجيهاً عاماً مناسباً للدعم والمهام العامة.{" "}
                <bdi>{form.instructions.length}/8000</bdi>
              </span>
            </div>
            {form.instructions.trim().length > 20 && (
              <details className="instructions-preview">
                <summary>معاينة التعليمات كما ستُعرض على النموذج</summary>
                <MarkdownContent content={form.instructions} />
              </details>
            )}
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">3</span>
              <div>
                <h3>النموذج اللغوي</h3>
              </div>
            </div>
            <div className="field-grid two">
              <div className="field">
                <label htmlFor="agent-provider">المزوّد</label>
                <select
                  id="agent-provider"
                  className="select-input"
                  value={form.provider}
                  onChange={(event) => changeProvider(event.target.value)}
                >
                  {providers.map((provider) => (
                    <option
                      key={provider.id}
                      value={provider.id}
                      disabled={!provider.configured && provider.id !== form.provider}
                    >
                      {provider.title_ar}
                      {provider.is_demo ? " — جاهز" : provider.configured ? " — مهيأ" : " — يحتاج مفتاحاً"}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="agent-model">النموذج</label>
                <input
                  id="agent-model"
                  className="text-input"
                  dir="ltr"
                  list="agent-model-suggestions"
                  value={form.model}
                  onChange={(event) => set("model", event.target.value)}
                  placeholder={
                    selectedProvider?.is_demo
                      ? "demo-agent"
                      : selectedProvider?.models[0] ?? "gpt-6.3-astra"
                  }
                  maxLength={120}
                  autoComplete="off"
                  spellCheck={false}
                />
                <datalist id="agent-model-suggestions">
                  {(selectedProvider?.models ?? [form.model]).map((model) => (
                    <option key={model} value={model} />
                  ))}
                </datalist>
                <span className="field-hint">
                  {selectedProvider?.is_demo
                    ? "المحاكي التجريبي يستخدم demo-agent."
                    : "اقتراحات فقط؛ يمكنك كتابة أي اسم نموذج يدعمه المزوّد."}
                </span>
              </div>
            </div>
            {selectedProvider && (
              <div className={`provider-note ${selectedProvider.configured ? "" : "is-warning"}`}>
                {selectedProvider.configured ? <Info size={16} /> : <KeyRound size={16} />}
                <div>
                  <small>
                    {selectedProvider.is_demo
                      ? "جاهز للاستخدام دون مفتاح."
                      : selectedProvider.configured
                        ? selectedProvider.requires_key
                          ? `المفتاح محفوظ (${selectedProvider.key_masked || "مخصص"}).`
                          : `العنوان الفعّال: ${selectedProvider.base_url}`
                        : selectedProvider.key_hint_ar}
                  </small>
                  {selectedOutputLimit > 0 && (
                    <small className="provider-token-line">
                      سقف الإخراج التلقائي: {formatNumber(selectedOutputLimit)} رمز لكل استدعاء.
                    </small>
                  )}
                  {onManageProviders && !selectedProvider.is_demo && (
                    <button
                      type="button"
                      className="provider-note-link"
                      onClick={() => {
                        onClose();
                        onManageProviders();
                      }}
                    >
                      <KeyRound size={13} />
                      {selectedProvider.configured
                        ? "إدارة إعدادات المزوّد"
                        : "أدخل المفتاح من صفحة المزوّدين"}
                    </button>
                  )}
                </div>
              </div>
            )}
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">4</span>
              <div>
                <h3>الأدوات المصرّح بها</h3>
              </div>
            </div>
            <div className="tool-options">
              {toolCollections.map((entry) =>
                entry.kind === "tool" ? renderToolOption(entry.tool) : renderToolGroup(entry.group),
              )}
            </div>
            {tools.length === 0 && <p className="empty-note">لم تُسجَّل أدوات بعد.</p>}
            {form.tools.length === 0 && (
              <p className="inline-warning">فعّل أداة واحدة على الأقل ليصل الوكيل إلى البيانات والملفات.</p>
            )}
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">5</span>
              <div>
                <h3>المهارات المركّبة</h3>
              </div>
            </div>
            {skills.length === 0 ? (
              <p className="empty-note">لا توجد مهارات في المكتبة بعد.</p>
            ) : (
              <div className="skill-options">
                {skills.map((skill) => {
                  const checked = form.skills.includes(skill.id);
                  const missing = skill.required_tools.filter((tool) => !form.tools.includes(tool));
                  const locked = missing.length > 0;
                  return (
                    <button
                      key={skill.id}
                      type="button"
                      role="checkbox"
                      aria-checked={checked}
                      aria-disabled={locked}
                      disabled={locked}
                      className={`skill-option ${checked ? "is-checked" : ""} ${locked ? "is-locked" : ""}`}
                      onClick={() => toggleSkill(skill)}
                      title={locked ? "فعّل الأدوات المطلوبة أولاً لتركيب هذه المهارة." : skill.description}
                    >
                      <AgentAvatar icon={skill.icon} color={skill.color} size={36} />
                      <span className="skill-option-body">
                        <span className="skill-option-title">
                          {skill.name}
                          <code dir="ltr">{skill.id}</code>
                          <em>الإصدار {skill.version}</em>
                        </span>
                        <span className="skill-option-desc">{skill.description}</span>
                        <span className={`skill-option-requires ${locked ? "is-missing" : ""}`}>
                          {locked ? (
                            <>
                              <Lock size={12} /> يتطلب تفعيل:{" "}
                              {missing.map((name) => toolTitle(tools, name)).join("، ")}
                            </>
                          ) : skill.required_tools.length > 0 ? (
                            <>
                              <Wrench size={12} /> الأدوات المطلوبة مفعّلة:{" "}
                              {skill.required_tools.map((name) => toolTitle(tools, name)).join("، ")}
                            </>
                          ) : (
                            <>
                              <ShieldCheck size={12} /> لا تتطلب أدوات إضافية
                            </>
                          )}
                        </span>
                      </span>
                      <span className={`toggle-check ${checked ? "is-on" : ""}`} aria-hidden="true">
                        {checked && <span />}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
            {form.skills.length > 0 && (
              <p className="skill-selection-note">
                <Puzzle size={13} /> المهارات المركّبة: {form.skills.length}
              </p>
            )}
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">6</span>
              <div>
                <h3>الحدود والذاكرة</h3>
              </div>
            </div>
            <div className="range-field">
              <div className="range-head">
                <label htmlFor="agent-max-steps">الحد الأقصى لخطوات التنفيذ</label>
                <div className="limit-head-actions">
                  <span className="range-value">
                    {form.unlimited_steps ? "بلا حد" : `${form.max_steps} خطوات`}
                  </span>
                  <button
                    type="button"
                    role="checkbox"
                    aria-checked={form.unlimited_steps}
                    className={`unlimited-check ${form.unlimited_steps ? "is-on" : ""}`}
                    onClick={() => set("unlimited_steps", !form.unlimited_steps)}
                    title="السماح للوكيل باستخدام الأدوات دون حد ثابت من التطبيق"
                  >
                    <span className="unlimited-check-box">
                      {form.unlimited_steps && <Check size={12} />}
                    </span>
                    بلا حد
                  </button>
                </div>
              </div>
              <input
                id="agent-max-steps"
                type="range"
                min={1}
                max={12}
                step={1}
                value={form.max_steps}
                disabled={form.unlimited_steps}
                onChange={(event) => set("max_steps", Number(event.target.value))}
              />
              <p className="field-hint">
                أقصى عدد جولات لاستخدام الأدوات قبل صياغة الإجابة النهائية.
              </p>
              {form.unlimited_steps && (
                <p className="unlimited-warning" role="note">
                  <AlertTriangle size={13} />
                  لن يفرض التطبيق حداً على جولات الأدوات؛ سيستمر الوكيل حتى يقرر التوقف أو يصل
                  إلى حد سياق النموذج. قد يطيل هذا التنفيذ ويستهلك رموزاً وتكلفة أكبر.
                </p>
              )}
            </div>

            <div className="range-field output-limit-field">
              <div className="range-head">
                <label htmlFor="agent-max-output-tokens">سقف رموز الإخراج لكل استدعاء</label>
                <span className="range-value">
                  {effectiveOutputLimit > 0
                    ? `${formatNumber(effectiveOutputLimit)} رمز`
                    : "غير مطبّق"}
                </span>
              </div>
              <div className="output-limit-controls">
                <input
                  id="agent-max-output-tokens"
                  type="number"
                  className="text-input output-limit-input"
                  min={0}
                  max={32768}
                  step={64}
                  value={form.max_output_tokens}
                  onChange={(event) => {
                    const raw = Number(event.target.value);
                    set(
                      "max_output_tokens",
                      Number.isFinite(raw) ? Math.min(32768, Math.max(0, Math.floor(raw))) : 0,
                    );
                  }}
                />
                <button
                  type="button"
                  className="ghost-mini-btn"
                  onClick={() => set("max_output_tokens", 0)}
                  disabled={form.max_output_tokens === 0}
                >
                  استخدام التلقائي
                </button>
              </div>
              <p className="field-hint">
                حد أقصى لطول الرد الواحد؛ القيمة 0 تستخدم السقف التلقائي
                {selectedOutputLimit > 0 ? ` (${formatNumber(selectedOutputLimit)} هنا)` : ""}.
              </p>
            </div>

            <div className="switch-row">
              <div>
                <strong>ذاكرة المحادثة</strong>
                <p>تمرير ملخصات آخر المهام الناجحة إلى المهمة الجديدة.</p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={form.memory_enabled}
                aria-label="تفعيل ذاكرة المحادثة"
                className={`switch ${form.memory_enabled ? "is-on" : ""}`}
                onClick={() => set("memory_enabled", !form.memory_enabled)}
              >
                <span />
              </button>
            </div>

            {form.memory_enabled && (
              <div className="range-field range-sub">
                <div className="range-head">
                  <label htmlFor="agent-memory-window">نافذة الذاكرة</label>
                  <div className="limit-head-actions">
                    <span className="range-value">
                      {form.unlimited_memory
                        ? "بلا حد"
                        : `${form.memory_window} مهام سابقة`}
                    </span>
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={form.unlimited_memory}
                      className={`unlimited-check ${form.unlimited_memory ? "is-on" : ""}`}
                      onClick={() => set("unlimited_memory", !form.unlimited_memory)}
                      title="تمرير جميع مهام الوكيل السابقة بدلاً من آخر عدد محدود"
                    >
                      <span className="unlimited-check-box">
                        {form.unlimited_memory && <Check size={12} />}
                      </span>
                      بلا حد
                    </button>
                  </div>
                </div>
                <input
                  id="agent-memory-window"
                  type="range"
                  min={1}
                  max={10}
                  step={1}
                  value={form.memory_window}
                  disabled={form.unlimited_memory}
                  onChange={(event) => set("memory_window", Number(event.target.value))}
                />
                <p className="field-hint">عدد المهام السابقة التي تُمرَّر إلى النموذج.</p>
                {form.unlimited_memory && (
                  <p className="unlimited-warning" role="note">
                    <AlertTriangle size={13} />
                    ستُمرَّر جميع مهام الوكيل الناجحة السابقة إلى النموذج بدلاً من آخر عدد محدد؛
                    قد يستهلك ذلك نافذة السياق بسرعة ويزيد الرموز والتكلفة.
                  </p>
                )}
              </div>
            )}
          </section>
        </div>

        <div className="modal-foot">
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
              إلغاء
            </button>
            <button type="button" className="btn btn-primary" onClick={submit} disabled={saving}>
              {saving && <Loader2 size={16} className="spin" />}
              {isEdit ? "حفظ التعديلات" : "إنشاء الوكيل"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
