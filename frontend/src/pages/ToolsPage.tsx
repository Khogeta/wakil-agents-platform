import { useState } from "react";
import {
  Calculator,
  Camera,
  ChevronDown,
  Code2,
  Database,
  FilePlus,
  FileSearch,
  FileText,
  FolderOpen,
  Globe,
  MessageSquareQuote,
  Plug,
  Puzzle,
  Settings,
  ShieldCheck,
  SquarePen,
  Wrench,
} from "lucide-react";
import type { StorageInfo, ToolInfo } from "../types";
import { formatNumber, integrationKindLabel, prettyJson } from "../lib/format";
import {
  groupToolCollections,
  isExternalTool,
  riskTone,
  safeDomId,
  toolCountLabel,
  type ExternalToolGroup,
} from "../lib/tools";

interface ToolsPageProps {
  tools: ToolInfo[];
  storage: StorageInfo | null;
  skillCount: number;
  onManageIntegrations?: () => void;
  onManageStorage?: () => void;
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
  screen_capture: { icon: Camera, tone: "violet", step: "التقاط الشاشة وتحليلها بصرياً" },
  web_browse: { icon: Globe, tone: "amber", step: "بحث ويب وجلب صفحات عامة" },
};

export function ToolsPage({
  tools,
  storage,
  skillCount,
  onManageIntegrations,
  onManageStorage,
}: ToolsPageProps) {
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
          <span className={`risk-chip risk-${riskTone(tool.risk_ar)}`}>
            مستوى الخطورة: {tool.risk_ar}
          </span>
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
            <pre dir="ltr">{prettyJson(tool.parameters)}</pre>
          </div>
        )}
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
            <p>الأدوات المتاحة للوكلاء وصلاحياتها ومخططات مدخلاتها.</p>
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
                <div className="storage-banner-actions">
                  <span className={`storage-mode-badge ${storage.is_desktop ? "is-desktop" : ""}`}>
                    {storage.is_desktop ? "نسخة سطح المكتب" : "خادم محلي"}
                  </span>
                  {onManageStorage && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-small"
                      onClick={onManageStorage}
                    >
                      <Settings size={14} />
                      إعدادات المواقع
                    </button>
                  )}
                </div>
              </div>
              <code className="storage-banner-path" dir="ltr">
                {storage.files_dir}
              </code>
              <p>
                {storage.is_desktop
                  ? "مسار بيانات نسخة سطح المكتب، منفصل عن مجلد المشروع."
                  : "المسار الفعّال لملفات المعرفة عند تشغيل الخادم المحلي."}
              </p>
              <p className="storage-banner-backups">
                النسخ الاحتياطية: <code dir="ltr">{storage.backups_dir}</code>
                <br />
                لقطات الشاشة: <code dir="ltr">{storage.screenshots_dir}</code>
              </p>
            </div>
          </section>
        )}

        <div className="tools-grid">
          {collections.map((entry) =>
            entry.kind === "tool" ? renderToolCard(entry.tool) : renderExternalGroup(entry.group),
          )}
        </div>
      </div>
    </div>
  );
}
