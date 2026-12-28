import type { Agent, Provider, ToolInfo, TraceStep } from "../types";

const numberFormatter = new Intl.NumberFormat("en-US");

export function formatNumber(value: number): string {
  return numberFormatter.format(Math.round(value));
}

export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return "0.00 ث";
  if (ms < 1000) return `${(ms / 1000).toFixed(2)} ث`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} ث`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes} د ${seconds} ث`;
}

export function formatCost(usd: number, provider?: string): string {
  if (provider === "demo") return "مجاني (تجريبي)";
  if (provider === "ollama") return "مجاني محلياً";
  if (!usd) return "$0.00";
  if (usd < 0.01) return `$${usd.toFixed(6)}`;
  return `$${usd.toFixed(4)}`;
}

const dateFormatter = new Intl.DateTimeFormat("ar-EG", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  calendar: "gregory",
  numberingSystem: "latn",
});

const shortDateFormatter = new Intl.DateTimeFormat("ar-EG", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  calendar: "gregory",
  numberingSystem: "latn",
});

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return dateFormatter.format(date);
}

export function formatShortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return shortDateFormatter.format(date);
}

export function relativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 60) return "الآن";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `منذ ${minutes} د`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `منذ ${hours} س`;
  const days = Math.round(hours / 24);
  if (days === 1) return "أمس";
  if (days < 7) return `منذ ${days} أيام`;
  return shortDateFormatter.format(date);
}

export function providerTitle(providers: Provider[], providerId: string): string {
  return providers.find((p) => p.id === providerId)?.title_ar ?? providerId;
}

export function providerEnvironment(provider?: Provider): string {
  if (!provider) return "";
  if (provider.is_demo) return "تجريبي محلي";
  if (provider.id === "ollama") return "محلي";
  return "سحابي";
}

export function toolTitle(tools: ToolInfo[], toolName: string): string {
  return tools.find((tool) => tool.name === toolName)?.title_ar ?? toolName;
}

export function statusLabel(status: string): string {
  if (status === "completed") return "مكتمل";
  if (status === "failed") return "فشل";
  if (status === "awaiting_approval") return "بانتظار الموافقة";
  return status;
}

export function stepTypeLabel(step: TraceStep): string {
  if (step.type === "llm") return "استدعاء النموذج";
  if (step.type === "tool") return "استدعاء أداة";
  if (step.type === "approval") return "موافقة بشرية";
  if (step.type === "final") return "اكتمال";
  if (step.type === "error") return "خطأ";
  return "خطوة";
}

export function integrationKindLabel(kind: string): string {
  if (kind === "mcp") return "MCP";
  if (kind === "rest") return "REST";
  if (kind === "builtin") return "أداة داخلية";
  return kind;
}

export function authTypeLabel(authType: string): string {
  if (authType === "bearer") return "رمز Bearer";
  if (authType === "header") return "ترويسة مخصصة";
  if (authType === "oauth") return "OAuth عبر المتصفح";
  return "دون مصادقة";
}

export function agentColorVars(color: Agent["color"]): { color: string; soft: string } {
  const map: Record<Agent["color"], { color: string; soft: string }> = {
    teal: { color: "var(--tone-teal)", soft: "var(--tone-teal-soft)" },
    amber: { color: "var(--tone-amber)", soft: "var(--tone-amber-soft)" },
    violet: { color: "var(--tone-violet)", soft: "var(--tone-violet-soft)" },
    rose: { color: "var(--tone-rose)", soft: "var(--tone-rose-soft)" },
    sky: { color: "var(--tone-sky)", soft: "var(--tone-sky-soft)" },
    lime: { color: "var(--tone-lime)", soft: "var(--tone-lime-soft)" },
  };
  return map[color] ?? map.teal;
}

export function truncate(text: string, max: number): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length <= max ? clean : `${clean.slice(0, max - 1)}…`;
}

export function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}
