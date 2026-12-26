import { useState } from "react";
import {
  BookOpen,
  Calculator,
  CheckCircle2,
  ChevronDown,
  Code2,
  Database,
  FileText,
  Globe,
  Layers,
  LineChart,
  Lock,
  MessageSquareQuote,
  Network,
  Plug,
  Puzzle,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import type { ToolInfo } from "../types";
import { formatNumber, integrationKindLabel, prettyJson } from "../lib/format";
import {
  groupToolCollections,
  isExternalTool,
  safeDomId,
  toolCountLabel,
  type ExternalToolGroup,
} from "../lib/tools";

interface ToolsPageProps {
  tools: ToolInfo[];
  skillCount: number;
  onManageIntegrations?: () => void;
}

const TOOL_META: Record<
  string,
  { icon: typeof Calculator; tone: string; step: string }
> = {
  calculator: { icon: Calculator, tone: "teal", step: "حساب محلي آمن" },
  database_lookup: { icon: Database, tone: "amber", step: "استعلام قراءة فقط" },
  file_reader: { icon: FileText, tone: "violet", step: "وصول مقيد لمجلد المعرفة" },
};

const SECURITY_POINTS = [
  {
    icon: ShieldCheck,
    title: "صلاحيات صريحة لكل أداة",
    text: "كل أداة تُعرّف بمخطط واضح للمدخلات ونطاق صلاحيات محدد. الوكيل لا يرى ولا يستدعي إلا الأدوات التي فعّلتها له من إعداداته.",
  },
  {
    icon: Lock,
    title: "القراءة فقط هي الأصل",
    text: "أداتا قاعدة البيانات والملفات لا تعدّلان أي بيانات: الأولى تقبل استعلامات قراءة فقط ضمن جداول مسموحة، والثانية محصورة داخل مجلد المعرفة ولا تستطيع الخروج منه.",
  },
  {
    icon: Code2,
    title: "بلا تنفيذ كود عشوائي",
    text: "الآلة الحاسبة لا تستخدم تنفيذ الأوامر أو الدوال المدمجة الخطرة، بل تحلل العبارة الحسابية إلى شجرة نحوية وتقبل عمليات محددة فقط.",
  },
  {
    icon: Plug,
    title: "موافقة بشرية للعمليات الخارجية الحساسة",
    text: "أدوات MCP و REST المعلَّمة بأنها حساسة توقف التنفيذ قبل كل استدعاء وتُحفظ حالته حتى تختار الموافقة أو الرفض. لا تُرسل أي بيانات للخدمة الخارجية قبل قرارك، ويُسجَّل القرار في أثر التنفيذ.",
  },
];

const ROADMAP = [
  {
    number: "1",
    title: "المحرّك الأساسي",
    icon: Layers,
    status: "مفعّلة الآن",
    text: "واجهة برمجية سريعة، محرّك تنفيذ مبني على LangGraph (مكتبة لبناء تدفّقات عمل الوكلاء)، استدعاء أدوات مهيكل، ثلاث أدوات أصلية، وسجل أثر كامل مع الرموز والتكلفة التقديرية.",
    active: true,
  },
  {
    number: "2",
    title: "المهارات وسجل الأدوات",
    icon: Puzzle,
    status: "مفعّلة الآن",
    text: "حِزَم مهارات قابلة لإعادة الاستخدام تُركَّب على أكثر من وكيل، تُحمَّل ديناميكياً من ملفات JSON منظمة في مجلد المهارات، مع فحص صلاحيات يمنع تركيب أي مهارة تتطلب أداة غير مفعّلة، وحقن منهجيتها ضمن تعليمات النظام.",
    active: true,
  },
  {
    number: "3",
    title: "بروتوكول MCP والتكاملات",
    icon: Plug,
    status: "مفعّلة الآن",
    text: "ربط أدوات خارجية عبر بروتوكول سياق النماذج (MCP) وواجهات REST، مع اكتشاف أدوات خادم MCP واختبار الاتصال، وتخزين الأسرار مقنّعة محلياً، وموافقة بشرية إلزامية للعمليات الحساسة كالإضافة والتعديل والحذف.",
    active: true,
  },
  {
    number: "4",
    title: "الذاكرة والاسترجاع",
    icon: BookOpen,
    status: "قادمة",
    text: "رفع مستندات PDF وCSV، تقطيعها، توليد تضمينات رقمية (Embeddings) للبحث الدلالي، والاسترجاع المعزز بالمصادر مع ذكر المراجع في الإجابة.",
    active: false,
  },
  {
    number: "5",
    title: "المراقبة والتقييم الموسّع",
    icon: LineChart,
    status: "قادمة",
    text: "لوحات متابعة أغنى، تكامل مع منصة التتبّع Langfuse، ومقاييس دورية لمعدل الخطأ ومتوسط الكلفة وجودة الإجابات.",
    active: false,
  },
  {
    number: "6",
    title: "تدفّقات متعددة الوكلاء",
    icon: Network,
    status: "قادمة",
    text: "وكيل مشرف يوزّع المهام على وكلاء متخصصين، نقاط حفظ لاستئناف التنفيذ، ومجموعات تقييم واختبارات انحدار لقياس النجاح واختيار الأدوات وجودة الرد.",
    active: false,
  },
];

export function ToolsPage({ tools, skillCount, onManageIntegrations }: ToolsPageProps) {
  const [openSchemas, setOpenSchemas] = useState<Record<string, boolean>>({});
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});
  const collections = groupToolCollections(tools);
  const externalTools = tools.filter(isExternalTool);
  const externalGroupsCount = collections.filter((entry) => entry.kind === "group").length;

  const toggleGroup = (key: string) => {
    setOpenGroups((previous) => ({ ...previous, [key]: !previous[key] }));
  };

  const renderToolCard = (tool: ToolInfo) => {
    const isExternal = isExternalTool(tool);
    const externalSpec = tool.source === "mcp" || tool.source === "rest" ? tool.source : "rest";
    const meta = isExternal
      ? {
          icon: externalSpec === "mcp" ? Plug : Globe,
          tone: externalSpec === "mcp" ? "violet" : "amber",
          step: `أداة خارجية عبر ${integrationKindLabel(externalSpec)}`,
        }
      : (TOOL_META[tool.name] ?? { icon: Wrench, tone: "teal", step: "أداة مسجّلة" });
    const Icon = meta.icon;
    const open = Boolean(openSchemas[tool.name]);
    const needsApproval = Boolean(tool.requires_approval);
    return (
      <article key={tool.name} className={`tool-card tone-${meta.tone}`}>
        <div className="tool-card-head">
          <span className="tool-card-icon">
            <Icon size={24} />
          </span>
          <div className="tool-card-title">
            <h2>{tool.title_ar}</h2>
            <code dir="ltr">{tool.name}</code>
          </div>
          {needsApproval ? (
            <span className="ready-pill is-warn">
              <ShieldCheck size={12} />
              بموافقة بشرية
            </span>
          ) : (
            <span className="ready-pill is-ready">
              <i />
              جاهزة
            </span>
          )}
        </div>

        <div className="tool-tags">
          <span className="tool-tag">{tool.category_ar}</span>
          <span className="tool-tag is-soft">{meta.step}</span>
          {isExternal && tool.integration_name && (
            <span className="tool-tag is-soft">
              التكامل: {tool.integration_name}
            </span>
          )}
        </div>

        <p className="tool-desc">{tool.description_ar}</p>

        <div className="tool-permission">
          <ShieldCheck size={16} />
          <div>
            <small>الصلاحية الممنوحة</small>
            <strong>{tool.permission_ar}</strong>
          </div>
          <span className="risk-chip">مستوى الخطورة: {tool.risk_ar}</span>
        </div>

        <div className="tool-example">
          <MessageSquareQuote size={15} />
          <div>
            <small>مثال على مهمة تستدعيها</small>
            <p>{tool.example_ar}</p>
          </div>
        </div>

        <button
          type="button"
          className="tool-schema-toggle"
          onClick={() => setOpenSchemas((previous) => ({ ...previous, [tool.name]: !previous[tool.name] }))}
          aria-expanded={open}
        >
          <span>
            <Code2 size={15} />
            مخطط المدخلات (JSON Schema)
          </span>
          <ChevronDown size={16} className={open ? "is-rotated" : ""} />
        </button>
        {open && (
          <div className="tool-schema">
            <p>
              مخطط JSON (صيغة معيارية لوصف البيانات) يحدد الحقول التي تقبلها الأداة وأنواعها
              وحدودها، ويتحقق منها المحرّك قبل التنفيذ.
            </p>
            <pre dir="ltr">{prettyJson(tool.parameters)}</pre>
          </div>
        )}

        <p className="tool-card-foot">
          <Sparkles size={13} />
          {isExternal
            ? needsApproval
              ? "أداة خارجية حساسة: لا تُستدعى إلا إذا فعّلها الوكيل، ويتوقف التنفيذ لطلب موافقتك قبل كل استدعاء."
              : "أداة خارجية مفعّلة للتنفيذ المباشر: لا تُستدعى إلا إذا فعّلها الوكيل من صفحة «الوكلاء»."
            : "لا تُستدعى هذه الأداة إلا إذا فعّلها الوكيل من صفحة «الوكلاء»."}
        </p>
      </article>
    );
  };

  const renderExternalGroup = (group: ExternalToolGroup) => {
    const open = Boolean(openGroups[group.key]);
    const needsApproval = group.tools.some((tool) => tool.requires_approval);
    const GroupIcon = group.kind === "rest" ? Globe : Plug;
    const kindLabel = integrationKindLabel(group.kind);
    const bodyId = safeDomId("tool-group-body", group.key);
    return (
      <article
        key={group.key}
        className={`tool-group-card tone-${group.kind === "rest" ? "amber" : "violet"} ${open ? "is-open" : ""}`}
      >
        <button
          type="button"
          className="tool-group-toggle"
          onClick={() => toggleGroup(group.key)}
          aria-expanded={open}
          aria-controls={bodyId}
        >
          <span className="tool-card-icon">
            <GroupIcon size={24} />
          </span>
          <span className="tool-group-heading">
            <span className="tool-group-eyebrow">
              <span>تكامل خارجي · {kindLabel}</span>
              <span className="tool-group-count">{toolCountLabel(group.tools.length)}</span>
              {needsApproval && (
                <span className="tool-group-warn">
                  <ShieldCheck size={11} />
                  أدوات بموافقة بشرية
                </span>
              )}
            </span>
            <strong>{group.title}</strong>
          </span>
          <span className="tool-group-side">
            <span className="tool-group-hint">{open ? "إخفاء الأدوات" : "عرض الأدوات"}</span>
            <span className="tool-group-chevron" aria-hidden="true">
              <ChevronDown size={18} />
            </span>
          </span>
        </button>
        {open && (
          <div id={bodyId} className="tool-group-body">
            <div className="tools-grid is-nested">{group.tools.map(renderToolCard)}</div>
          </div>
        )}
      </article>
    );
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">التوسّع والأمان</span>
            <h1>سجل الأدوات</h1>
            <p>
              الأدوات هي الجسور بين الوكيل والعالم الخارجي. كل أداة هنا مسجّلة بمخطط صريح
              للمدخلات وصلاحيات محددة، سواء كانت أداة أصلية داخلية أو أداة خارجية عبر MCP أو REST،
              ولا يستطيع أي وكيل استدعاءها إلا إذا كانت مفعّلة في إعداداته.
            </p>
          </div>
          <div className="page-actions">
            {onManageIntegrations && (
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={onManageIntegrations}
              >
                <Plug size={15} /> إدارة التكاملات
              </button>
            )}
            <span className="summary-chip is-static">
              <Wrench size={15} /> {tools.length} أدوات مسجّلة
            </span>
            {externalGroupsCount > 0 && (
              <span className="summary-chip is-static">
                <Plug size={15} /> {formatNumber(externalGroupsCount)} تكاملات خارجية
              </span>
            )}
            {externalTools.length > 0 && (
              <span className="summary-chip is-static">
                <Wrench size={15} /> {formatNumber(externalTools.length)} أدوات خارجية
              </span>
            )}
            <span className="summary-chip is-static">
              <Puzzle size={15} /> {skillCount} مهارات محمّلة من الملفات
            </span>
          </div>
        </header>

        <div className="tools-grid">
          {collections.map((entry) =>
            entry.kind === "tool" ? renderToolCard(entry.tool) : renderExternalGroup(entry.group),
          )}
        </div>

        <section className="info-section">
          <div className="section-heading">
            <span className="section-icon">
              <ShieldCheck size={20} />
            </span>
            <div>
              <h2>ضوابط الأمان عبر المراحل</h2>
              <p>الأمن جزء من تصميم الأدوات نفسها، لا إضافة لاحقة عليها.</p>
            </div>
          </div>
          <div className="security-grid">
            {SECURITY_POINTS.map((point) => {
              const Icon = point.icon;
              return (
                <div key={point.title} className="security-card">
                  <span className="security-icon">
                    <Icon size={19} />
                  </span>
                  <h3>{point.title}</h3>
                  <p>{point.text}</p>
                </div>
              );
            })}
          </div>
        </section>

        <section className="info-section roadmap-section">
          <div className="section-heading">
            <span className="section-icon">
              <Layers size={20} />
            </span>
            <div>
              <h2>خارطة الطريق: من المحرّك الأساسي إلى منصة متكاملة</h2>
              <p>
                المراحل الثلاث الأولى مفعّلة بالكامل في هذه النسخة. كل مرحلة تالية تضيف قدرة
                جديدة فوق الأساس نفسه دون إعادة بناء المنصة.
              </p>
            </div>
          </div>
          <div className="roadmap-grid">
            {ROADMAP.map((phase) => {
              const Icon = phase.icon;
              return (
                <article key={phase.number} className={`roadmap-card ${phase.active ? "is-active" : ""}`}>
                  <div className="roadmap-top">
                    <span className="roadmap-number">{phase.number}</span>
                    <span className={`roadmap-status ${phase.active ? "is-active" : ""}`}>
                      {phase.active ? <CheckCircle2 size={13} /> : <Lock size={12} />}
                      {phase.status}
                    </span>
                  </div>
                  <h3>
                    <Icon size={18} />
                    {phase.title}
                  </h3>
                  <p>{phase.text}</p>
                </article>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
}
