import { useState, type CSSProperties } from "react";
import {
  AlertTriangle,
  Bot,
  Clock,
  FileJson,
  Loader2,
  Puzzle,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import type { Agent, SkillCatalog, SkillInfo, ToolInfo } from "../types";
import { ApiError } from "../lib/api";
import { agentColorVars, formatNumber, formatShortDate, toolTitle } from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";

interface SkillsPageProps {
  agents: Agent[];
  skills: SkillCatalog;
  tools: ToolInfo[];
  onReloadSkills: () => Promise<SkillCatalog>;
  onManageAgents: () => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

const SKILL_STEPS = [
  {
    icon: FileJson,
    title: "تعريف من ملف منظم",
    text: "كل مهارة ملف JSON مستقل داخل مجلد المهارات، يحدد الاسم والمنهجية والأدوات المطلوبة. أعد التحميل لالتقاط الملفات الجديدة أو المعدّلة.",
  },
  {
    icon: ShieldCheck,
    title: "فحص الصلاحيات قبل التركيب",
    text: "لا يمكن حفظ وكيل بمهارة تتطلب أداة غير مفعّلة لديه، ويُعاد الفحص عند كل تنفيذ. المهارة تنظّم العمل ولا تمنح أي صلاحية إضافية.",
  },
  {
    icon: Sparkles,
    title: "حقن المنهجية في التعليمات",
    text: "تُضاف تعليمات المهارة المركّبة إلى تعليمات النظام للوكيل، وتُسجَّل معرّفات المهارات المركّبة في أثر التنفيذ لكل مهمة.",
  },
];

function mountedAgentsFor(skillId: string, agents: Agent[]): Agent[] {
  return agents.filter((agent) => (agent.skills ?? []).includes(skillId));
}

function SkillCard({
  skill,
  agents,
  tools,
}: {
  skill: SkillInfo;
  agents: Agent[];
  tools: ToolInfo[];
}) {
  const palette = agentColorVars(skill.color);
  const mounted = mountedAgentsFor(skill.id, agents);
  const instructionLines = skill.instructions
    .split("\n")
    .map((line) => line.replace(/^-\s*/, "").trim())
    .filter(Boolean);
  const style = {
    "--skill-color": palette.color,
    "--skill-soft": palette.soft,
  } as CSSProperties;

  return (
    <article className="skill-card" style={style}>
      <div className="skill-card-head">
        <AgentAvatar icon={skill.icon} color={skill.color} size={46} />
        <div className="skill-card-title">
          <h2>{skill.name}</h2>
          <div className="skill-card-codes">
            <code dir="ltr">{skill.id}</code>
            <span>الإصدار {skill.version}</span>
          </div>
        </div>
        <span className="skill-category-pill">{skill.category}</span>
      </div>

      {skill.tags.length > 0 && (
        <div className="skill-tags">
          {skill.tags.map((tag) => (
            <span key={tag} className="skill-tag">
              {tag}
            </span>
          ))}
        </div>
      )}

      <p className="skill-desc">{skill.description}</p>

      <div className="skill-requires">
        <span className="skill-box-title">
          <ShieldCheck size={14} /> متطلبات الصلاحيات
        </span>
        {skill.required_tools.length === 0 ? (
          <span className="skill-free-chip">لا تتطلب أي أدوات — تصلح لأي وكيل</span>
        ) : (
          <div className="skill-chip-list">
            {skill.required_tools.map((name) => (
              <span key={name} className="skill-tool-chip">
                {toolTitle(tools, name)}
                <code dir="ltr">{name}</code>
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="skill-mounts">
        <span className="skill-box-title">
          <Bot size={14} /> مركّبة على
        </span>
        <div className="skill-chip-list">
          {mounted.length === 0 ? (
            <span className="no-tools-chip">غير مركّبة على أي وكيل بعد</span>
          ) : (
            mounted.map((agent) => (
              <span key={agent.id} className="skill-agent-chip">
                {agent.name}
              </span>
            ))
          )}
        </div>
      </div>

      <details className="skill-details">
        <summary>عرض المنهجية والأمثلة</summary>
        <div className="skill-details-body">
          <ul className="skill-instruction-list">
            {instructionLines.map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
          {skill.examples.length > 0 && (
            <div className="skill-examples">
              <small>أمثلة على مهام تناسبها</small>
              {skill.examples.map((example, index) => (
                <p key={index}>«{example}»</p>
              ))}
            </div>
          )}
        </div>
      </details>

      <p className="skill-card-foot">
        <FileJson size={13} />
        ملف التعريف: <code dir="ltr">{skill.source_file}</code>
      </p>
    </article>
  );
}

export function SkillsPage({
  agents,
  skills,
  tools,
  onReloadSkills,
  onManageAgents,
  notify,
}: SkillsPageProps) {
  const [reloading, setReloading] = useState(false);
  const [reloadError, setReloadError] = useState("");

  const mountsCount = agents.reduce((total, agent) => total + (agent.skills ?? []).length, 0);

  const reload = async () => {
    setReloading(true);
    setReloadError("");
    try {
      const catalog = await onReloadSkills();
      notify(
        catalog.errors.length > 0
          ? `أُعيد تحميل المكتبة. المهارات الصالحة: ${catalog.count}، والملفات التي تعذّر تحميلها: ${catalog.errors.length}.`
          : `أُعيد تحميل المكتبة. المهارات الصالحة: ${catalog.count}.`,
        catalog.errors.length > 0 ? "info" : "success",
      );
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر إعادة تحميل مكتبة المهارات. تأكد من تشغيل الخادم ثم حاول مرة أخرى.";
      setReloadError(message);
      notify(message, "error");
    } finally {
      setReloading(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">المكتبة القابلة لإعادة الاستخدام</span>
            <h1>المهارات</h1>
            <p>
              حِزَم مهارات منظمة في ملفات JSON تصف منهجيات عمل جاهزة لإعادة الاستخدام. اربط
              المهارة بأكثر من وكيل، وسيُتحقق تلقائياً من أن كل أدواتها المطلوبة مفعّلة قبل
              تركيبها؛ فالمهارة تنظّم العمل ولا تمنح أي صلاحيات إضافية.
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-ghost" onClick={onManageAgents}>
              <Bot size={16} />
              إدارة الوكلاء
            </button>
            <button type="button" className="btn btn-primary" onClick={() => void reload()} disabled={reloading}>
              {reloading ? <Loader2 size={16} className="spin" /> : <RefreshCw size={16} />}
              إعادة التحميل من الملفات
            </button>
          </div>
        </header>

        <div className="agents-summary">
          <span className="summary-chip">
            <Puzzle size={15} /> المهارات المحمّلة: {formatNumber(skills.items.length)}
          </span>
          <span className="summary-chip">
            <Bot size={15} /> مرات التركيب على الوكلاء: {formatNumber(mountsCount)}
          </span>
          <span className={`summary-chip ${skills.errors.length > 0 ? "" : "is-muted"}`}>
            <AlertTriangle size={15} /> ملفات بها أخطاء: {formatNumber(skills.errors.length)}
          </span>
          <span className="summary-chip is-muted">
            <Clock size={15} /> آخر تحميل:{" "}
            {skills.loaded_at ? formatShortDate(skills.loaded_at) : "—"}
          </span>
        </div>

        {reloadError && (
          <p className="inline-warning skill-reload-error" role="alert">
            {reloadError}
          </p>
        )}

        {skills.errors.length > 0 && (
          <section className="skill-errors" role="alert">
            <div className="skill-errors-head">
              <AlertTriangle size={18} />
              <div>
                <h2>ملفات مهارات لم تُحمَّل</h2>
                <p>
                  تم تجاهل الملفات التالية مع استمرار عمل بقية المكتبة. صحّح كل ملف ثم أعد التحميل
                  من الملفات.
                </p>
              </div>
            </div>
            <ul>
              {skills.errors.map((error, index) => (
                <li key={`${error.file}-${index}`}>
                  <code dir="ltr">{error.file}</code>
                  <span>{error.message}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="skill-steps">
          {SKILL_STEPS.map((step) => {
            const Icon = step.icon;
            return (
              <div key={step.title} className="skill-step-card">
                <span className="skill-step-icon">
                  <Icon size={18} />
                </span>
                <div>
                  <h3>{step.title}</h3>
                  <p>{step.text}</p>
                </div>
              </div>
            );
          })}
        </div>

        {skills.items.length === 0 ? (
          <div className="empty-panel">
            <span className="empty-panel-icon">
              <Puzzle size={30} />
            </span>
            <h2>لا توجد مهارات محمّلة بعد</h2>
            <p>
              أضف ملفات JSON منظمة إلى مجلد المهارات في الخادم (المسار الافتراضي:{" "}
              <code dir="ltr">backend/data/skills</code>، ويمكن تغييره عبر المتغيّر{" "}
              <code dir="ltr">WAKIL_SKILLS_DIR</code>) ثم أعد التحميل من الملفات. يمكنك أيضاً
              تركيب المهارات المتاحة على أي وكيل من صفحة «الوكلاء».
            </p>
            <button type="button" className="btn btn-primary" onClick={() => void reload()} disabled={reloading}>
              {reloading ? <Loader2 size={16} className="spin" /> : <RefreshCw size={16} />}
              إعادة التحميل من الملفات
            </button>
          </div>
        ) : (
          <div className="skills-grid">
            {skills.items.map((skill) => (
              <SkillCard key={skill.id} skill={skill} agents={agents} tools={tools} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
