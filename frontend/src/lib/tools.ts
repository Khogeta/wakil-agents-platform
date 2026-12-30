import type { ToolInfo } from "../types";

export interface ExternalToolGroup {
  key: string;
  integrationId: string;
  title: string;
  kind: "mcp" | "rest";
  tools: ToolInfo[];
}

export type ToolCollection =
  | { kind: "tool"; key: string; tool: ToolInfo }
  | { kind: "group"; key: string; group: ExternalToolGroup };

export function isExternalTool(tool: ToolInfo): boolean {
  return tool.source === "mcp" || tool.source === "rest" || Boolean(tool.integration_id);
}

export function toolCountLabel(count: number): string {
  if (count === 1) return "أداة واحدة";
  if (count === 2) return "أداتان";
  if (count >= 3 && count <= 10) return `${count} أدوات`;
  return `${count} أداة`;
}

export type RiskTone = "low" | "medium" | "high";

export function riskTone(risk: string): RiskTone {
  const value = (risk || "").trim();
  if (value.startsWith("عال") || value.startsWith("مرتفع")) return "high";
  if (value.startsWith("متوسط")) return "medium";
  return "low";
}

/**
 * ترتيب عرض الأدوات: الأدوات الأصلية تظهر منفردة، وكل تكامل خارجي (MCP أو REST)
 * يظهر كمجموعة واحدة بعنوانه الذي سمّاه المستخدم وتُطوى أدواته افتراضياً.
 */
export function groupToolCollections(tools: ToolInfo[]): ToolCollection[] {
  const collections: ToolCollection[] = [];
  const groupIndexes = new Map<string, number>();

  for (const tool of tools) {
    if (!isExternalTool(tool)) {
      collections.push({ kind: "tool", key: `tool:${tool.name}`, tool });
      continue;
    }

    const key = tool.integration_id
      ? `integration:${tool.integration_id}`
      : `integration:${tool.source || "external"}:${tool.integration_name || tool.name}`;
    const existingIndex = groupIndexes.get(key);
    if (existingIndex !== undefined) {
      const existing = collections[existingIndex];
      if (existing?.kind === "group") {
        existing.group.tools.push(tool);
      }
      continue;
    }

    groupIndexes.set(key, collections.length);
    collections.push({
      kind: "group",
      key,
      group: {
        key,
        integrationId: tool.integration_id ?? "",
        title: (tool.integration_name || "").trim() || tool.title_ar || "تكامل خارجي",
        kind: tool.source === "rest" ? "rest" : "mcp",
        tools: [tool],
      },
    });
  }

  return collections;
}

export function safeDomId(prefix: string, key: string): string {
  return `${prefix}-${key.replace(/[^A-Za-z0-9_-]/g, "-")}`;
}
