import { useState } from "react";
import {
  Calculator,
  ChevronDown,
  Code2,
  Database,
  FilePlus,
  FileSearch,
  FileText,
  FolderOpen,
  Globe,
  Lock,
  MessageSquareQuote,
  Plug,
  Puzzle,
  ShieldCheck,
  Sparkles,
  SquarePen,
  Wrench,
} from "lucide-react";
import type { StorageInfo, ToolInfo } from "../types";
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
  storage: StorageInfo | null;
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
  file_create: { icon: FilePlus, tone: "teal", step: "إنشاء ملف بموافقة بشرية" },
  file_edit: { icon: SquarePen, tone: "rose", step: "تعديل ملف بموافقة ونسخة احتياطية" },
  document_search: { icon: FileSearch, tone: "sky", step: "بحث دلالي موثّق بالمصادر" },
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
    text: "معظم الأدوات قراءة فقط: قاعدة البيانات تقبل استعلامات SELECT ضمن جداول مسموحة، وقارئ الملفات والبحث في المستندات يقرآن فقط. أما إنشاء الملفات وتعديلها فمحصوران داخل مجلد المعرفة، ولا يُنفَّذ أي منهما إلا بعد موافقة بشرية صريحة، مع منع الاستبدال والاحتفاظ بنسخة احتياطية قبل أي تعديل.",
  },
  {
    icon: Code2,
    title: "بلا تنفيذ كود عشوائي",
    text: "الآلة الحاسبة لا تستخدم تنفيذ الأوامر أو الدوال المدمجة الخطرة، بل تحلل العبارة الحسابية إلى شجرة نحوية وتقبل عمليات محددة فقط.",
  },
  {
    icon: Plug,
    title: "موافقة بشرية للعمليات الحساسة",
    text: "أدوات MCP و REST الحساسة وأداتا إنشاء الملفات وتعديلها توقف التنفيذ قبل كل استدعاء وتُحفظ حالته حتى تختار الموافقة أو الرفض. لا تُرسل أي بيانات للخدمة الخارجية ولا يُعدَّل أي ملف قبل قرارك، ويُعرض تفاصيل العملية ويُسجَّل القرار في أثر التنفيذ.",
  },
];

export function ToolsPage({ tools, storage, skillCount, onManageIntegrations }: ToolsPageProps) {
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
            : needsApproval
              ? "أداة كتابة محلية حساسة: لا تُستدعى إلا إذا فعّلها الوكيل، ويتوقف التنفيذ لطلب موافقتك قبل كل استدعاء."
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

        {storage && (
          <section className="storage-banner" aria-label="مجلد ملفات المعرفة الفعّال">
            <span className="storage-banner-icon">
              <FolderOpen size={22} />
            </span>
            <div className="storage-banner-body">
              <div className="storage-banner-head">
                <div>
                  <span className="storage-banner-kicker">أدوات الملفات تعمل على هذا المجلد</span>
                  <h2>مجلد ملفات المعرفة الفعّال</h2>
                </div>
                <span className={`storage-mode-badge ${storage.is_desktop ? "is-desktop" : ""}`}>
                  {storage.is_desktop ? "نسخة سطح المكتب" : "خادم محلي"}
                </span>
              </div>
              <code className="storage-banner-path" dir="ltr">
                {storage.files_dir}
              </code>
              <p>
                {storage.is_desktop ? (
                  <>
                    هذا هو المسار الفعلي الذي تقرأ منه أدوات المعرفة وتكتب فيه داخل نسخة سطح
                    المكتب. يقع عادةً داخل بيانات المستخدم، وهو منفصل عن مجلد المشروع{" "}
                    <code dir="ltr">backend/data/files</code>؛ لذلك لا تظهر تعديلات الوكيل في
                    نسخة المشروع تلقائياً.
                  </>
                ) : (
                  "هذا هو المسار الفعلي الذي تقرأ منه أدوات المعرفة وتكتب فيه عند تشغيل الخادم المحلي. أما نسخة سطح المكتب فتستخدم مجلداً منفصلاً داخل بيانات المستخدم."
                )}
              </p>
              <p className="storage-banner-backups">
                النسخ الاحتياطية لتعديلات الملفات:{" "}
                <code dir="ltr">{storage.backups_dir}</code>
              </p>
            </div>
          </section>
        )}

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
              <h2>ضوابط الأمان</h2>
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
      </div>
    </div>
  );
}
