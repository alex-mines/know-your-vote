import { ALLSIDES_ATTRIBUTION, ALLSIDES_LICENSE_URL, ALLSIDES_RATINGS_URL, LEAN_LABELS } from "@/lib/leanAttribution";
import type { ResearchBalance, ResearchClaim, ResearchSource } from "@/lib/types";

// Citations shared by the comparison panel and the Detail View. A source title links to the source in a new
// tab, with its outlet, its lean ("Not rated" for unrated, never center) and the exact quote from research.

export type SourceIndex = Map<string, ResearchSource>;

/** The sources behind one claim, each with its exact quote. */
export function SourceList({ claim, sources }: { claim: ResearchClaim; sources: SourceIndex }) {
  return (
    <ul>
      {claim.citations.map((citation, index) => {
        const source = sources.get(citation.source_id);
        if (!source) return null;
        return (
          <li key={`${citation.source_id}-${index}`}>
            <a href={source.url} target="_blank" rel="noopener noreferrer">
              {source.title}
            </a>{" "}
            <span className="hint">
              {source.outlet}, {LEAN_LABELS[source.lean] ?? "Not rated"}
            </span>
            <blockquote>{citation.quote}</blockquote>
          </li>
        );
      })}
    </ul>
  );
}

/** Claims and their sources, folded under "Sources (n)". */
export function ClaimCitations({ claims, sources }: { claims: ResearchClaim[]; sources: SourceIndex }) {
  if (claims.length === 0) return null;
  return (
    <details>
      <summary>Sources ({claims.length})</summary>
      <ul>
        {claims.map((claim) => (
          <li key={claim.id}>
            <p>{claim.text}</p>
            <SourceList claim={claim} sources={sources} />
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Shown wherever a lean label appears (RESEARCH_SPEC.md section 6, item 4). */
export function LeanAttribution({ testId = "allsides-attribution" }: { testId?: string }) {
  return (
    <p className="hint" data-testid={testId}>
      {ALLSIDES_ATTRIBUTION.replace(` (${ALLSIDES_LICENSE_URL})`, "")}{" "}
      <a href={ALLSIDES_LICENSE_URL} target="_blank" rel="noopener noreferrer">
        License
      </a>{" "}
      <a href={ALLSIDES_RATINGS_URL} target="_blank" rel="noopener noreferrer">
        AllSides ratings
      </a>
    </p>
  );
}

export function showsLean(sources: ResearchSource[]): boolean {
  return sources.some((s) => s.lean !== "unrated");
}

/** How many sources of each lean were used, with the research note. Counts only. */
export function BalanceLine({ balance, testId = "balance" }: { balance: ResearchBalance; testId?: string }) {
  return (
    <p className="hint" data-testid={testId}>
      Sources used: {balance.left} left, {balance.center} center, {balance.right} right, {balance.unrated} not rated.
      {balance.note ? ` ${balance.note}` : ""}
    </p>
  );
}
