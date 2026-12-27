import type { Run, SourceCitation } from "../types";

function asString(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

/**
 * يستخرج المراجع التي أعادتها أداة البحث في المستندات من خطوات التنفيذ،
 * مع إزالة التكرار والحفاظ على ترتيب أول ظهور.
 */
export function collectRunCitations(run: Run | null | undefined): SourceCitation[] {
  if (!run) return [];
  const seen = new Set<string>();
  const citations: SourceCitation[] = [];
  for (const step of run.steps) {
    if (step.type !== "tool" || step.tool !== "document_search") continue;
    const raw = step.meta?.citations;
    if (!Array.isArray(raw)) continue;
    for (const entry of raw) {
      if (!entry || typeof entry !== "object") continue;
      const item = entry as Record<string, unknown>;
      const citation = asString(item.citation);
      const document = asString(item.document);
      const documentId = asString(item.document_id);
      const location = asString(item.location);
      if (!citation && !document) continue;
      const key = `${documentId}|${citation}|${location}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const score = Number(item.score);
      citations.push({
        citation,
        document_id: documentId,
        document,
        title: asString(item.title) || document,
        location,
        score: Number.isFinite(score) ? score : 0,
        snippet: asString(item.snippet),
      });
    }
  }
  return citations;
}
