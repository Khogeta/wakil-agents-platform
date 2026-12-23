import {
  BarChart3,
  Bot,
  Briefcase,
  Calculator,
  Database,
  FileText,
  Search,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import type { AgentColor, AgentIconName } from "../types";
import { agentColorVars } from "../lib/format";
import type { CSSProperties } from "react";

const ICONS: Record<AgentIconName, LucideIcon> = {
  search: Search,
  "bar-chart": BarChart3,
  "file-text": FileText,
  bot: Bot,
  sparkles: Sparkles,
  database: Database,
  calculator: Calculator,
  briefcase: Briefcase,
};

export const AGENT_ICON_OPTIONS: { name: AgentIconName; label: string }[] = [
  { name: "sparkles", label: "عام" },
  { name: "search", label: "بحث" },
  { name: "bar-chart", label: "تحليل" },
  { name: "file-text", label: "تقارير" },
  { name: "database", label: "بيانات" },
  { name: "calculator", label: "حساب" },
  { name: "briefcase", label: "أعمال" },
  { name: "bot", label: "مساعد" },
];

export const AGENT_COLOR_OPTIONS: { name: AgentColor; label: string }[] = [
  { name: "teal", label: "زمردي" },
  { name: "amber", label: "عنبري" },
  { name: "violet", label: "بنفسجي" },
  { name: "rose", label: "وردي" },
  { name: "sky", label: "سماوي" },
  { name: "lime", label: "ليموني" },
];

export function AgentAvatar({
  icon,
  color,
  size = 40,
}: {
  icon: AgentIconName;
  color: AgentColor;
  size?: number;
}) {
  const Icon = ICONS[icon] ?? Sparkles;
  const palette = agentColorVars(color);
  const style = {
    width: size,
    height: size,
    borderRadius: Math.round(size * 0.3),
    background: palette.soft,
    color: palette.color,
    "--agent-color": palette.color,
    "--agent-soft": palette.soft,
  } as CSSProperties;
  return (
    <span className="agent-avatar" style={style} aria-hidden="true">
      <Icon size={Math.round(size * 0.48)} strokeWidth={2.2} />
    </span>
  );
}
