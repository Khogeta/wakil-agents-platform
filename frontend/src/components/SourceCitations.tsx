import { BookOpenText, FileText } from "lucide-react";
import type { SourceCitation } from "../types";
import { formatNumber } from "../lib/format";

interface SourceCitationsProps {
  citations: SourceCitation[];
  compact?: boolean;
}

export function SourceCitations({ citations, compact = false }: SourceCitationsProps) {
  if (citations.length === 0) return null;
  return (
    <section
      className={`source-citations ${compact ? "is-compact" : ""}`}
      aria-label="المصادر المستشهد بها"
    >
      <div className="source-citations-head">
        <span className="source-citations-title">
          <BookOpenText size={15} />
          المصادر المستشهد بها
        </span>
        <span className="source-citations-count">
          {formatNumber(citations.length)} {citations.length === 1 ? "مصدر" : "مصادر"}
        </span>
      </div>
      <ol className="source-citations-list">
        {citations.map((citation) => {
          const scorePercent = Math.round(Math.max(0, Math.min(1, citation.score)) * 100);
          return (
            <li key={`${citation.document_id}-${citation.citation}-${citation.location}`}>
              <article className="source-citation-card">
                <span className="source-citation-badge" dir="ltr">
                  {citation.citation || "[?]"}
                </span>
                <div className="source-citation-body">
                  <div className="source-citation-head">
                    <strong>{citation.title}</strong>
                    {citation.score > 0 && (
                      <span className="source-citation-score" title="درجة التشابه الدلالي">
                        تطابق {formatNumber(scorePercent)}%
                      </span>
                    )}
                  </div>
                  <div className="source-citation-meta">
                    <span>
                      <FileText size={12} />
                      <code dir="ltr">{citation.document}</code>
                    </span>
                    {citation.location && <span>{citation.location}</span>}
                  </div>
                  {!compact && citation.snippet && (
                    <p className="source-citation-snippet">{citation.snippet}</p>
                  )}
                </div>
              </article>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
