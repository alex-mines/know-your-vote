"use client";

import Link from "next/link";
import { type ReactNode, useEffect, useState } from "react";
import { CompareError, compare } from "@/lib/api";
import { TOPICS } from "@/lib/content";
import { ALLSIDES_ATTRIBUTION, ALLSIDES_LICENSE_URL, ALLSIDES_RATINGS_URL, LEAN_LABELS } from "@/lib/leanAttribution";
import { useProfile } from "@/lib/profileStore";
import type {
  Alignment,
  ComparisonIssue,
  ComparisonOk,
  ComparisonResult,
  ComparisonSubject,
  ComparisonTally,
  ResearchClaim,
  ResearchSource,
} from "@/lib/types";

// "How this fits you" (Instructions.md, "Detail View integration"). It describes where the voter's answers
// match and differ. It never recommends a vote, ranks candidates or shows a score.

export const DISCLAIMER = "This information is collected from the sources listed. It is not a voting recommendation.";

const BADGES: Record<Alignment, string> = { matches: "Matches", differs: "Differs", mixed: "Mixed", unclear: "Unclear" };
const TOPIC_NAMES = Object.fromEntries(TOPICS.map((t) => [t.id, t.name]));

type Loaded = { key: string } & ({ result: ComparisonResult } | { error: string });

export function ComparisonPanel({ contestId }: { contestId: string }) {
  const { profile, ready } = useProfile();
  const key = `${contestId}:${profile?.profile_hash ?? ""}`;
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    if (!ready || !profile) return;
    let cancelled = false;
    compare(contestId, profile)
      .then((result) => !cancelled && setLoaded({ key, result }))
      .catch((caught) => {
        const message = caught instanceof CompareError ? caught.message : new CompareError("").message;
        if (!cancelled) setLoaded({ key, error: message });
      });
    return () => {
      cancelled = true;
    };
    // The profile hash is in the key, so a profile edit (onProfileChange) starts a new comparison.
  }, [key, ready]);

  const current = loaded && loaded.key === key ? loaded : null;
  const result = current && "result" in current ? current.result : null;
  let body: ReactNode;
  if (!ready) body = <p className="hint">Loading...</p>;
  else if (!profile) body = <NeedsProfile />;
  else if (!current) body = <p className="hint">Comparing the sources with your answers...</p>;
  else if ("error" in current) body = <p className="error">{current.error}</p>;
  else if (result?.status === "ok") body = <Comparison result={result} />;
  else if (result?.status === "needs_research")
    body = <p className="notice">We are still collecting sources for this contest. Check back soon.</p>;
  else body = <NeedsProfile />;

  return (
    <section className="panel stack" aria-labelledby="how-this-fits-you" data-testid="comparison-panel">
      <h2 id="how-this-fits-you">How this fits you</h2>
      <p className="hint">{DISCLAIMER}</p>
      {body}
    </section>
  );
}

function NeedsProfile() {
  return (
    <p className="notice">
      Answer the survey to see how this contest fits your answers. <Link href="/welcome">Take the survey</Link>
    </p>
  );
}

// ---------------------------------------------------------------- the comparison

function Comparison({ result }: { result: ComparisonOk }) {
  const claims = new Map(result.claims.map((c) => [c.id, c]));
  const sources = new Map(result.sources.map((s) => [s.id, s]));
  const evidence = { claims, sources };
  const showsLean = result.sources.some((s) => s.lean !== "unrated");
  return (
    <div className="stack">
      {result.subjects.map((subject) => (
        <SubjectBlock key={subject.candidate_id ?? result.contest_id} subject={subject} evidence={evidence} />
      ))}
      {result.conflicts.length > 0 && (
        <div className="stack">
          <h3>Sources disagree</h3>
          <ul>
            {result.conflicts.map((conflict) => (
              <li key={conflict.about}>
                <p>{conflict.about}</p>
                <Citations claimIds={conflict.claim_ids} evidence={evidence} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {result.gaps.length > 0 && (
        <div>
          <h3>What the sources could not cover</h3>
          <ul>
            {result.gaps.map((gap) => (
              <li key={gap.about}>{gap.about}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="hint" data-testid="balance">
        Sources used: {result.balance.left} left, {result.balance.center} center, {result.balance.right} right,{" "}
        {result.balance.unrated} not rated.{result.balance.note ? ` ${result.balance.note}` : ""}
      </p>
      {showsLean && (
        <p className="hint" data-testid="allsides-attribution">
          {ALLSIDES_ATTRIBUTION.replace(` (${ALLSIDES_LICENSE_URL})`, "")}{" "}
          <a href={ALLSIDES_LICENSE_URL} target="_blank" rel="noopener noreferrer">
            License
          </a>{" "}
          <a href={ALLSIDES_RATINGS_URL} target="_blank" rel="noopener noreferrer">
            AllSides ratings
          </a>
        </p>
      )}
    </div>
  );
}

type Evidence = { claims: Map<string, ResearchClaim>; sources: Map<string, ResearchSource> };

function SubjectBlock({ subject, evidence }: { subject: ComparisonSubject; evidence: Evidence }) {
  const ranked = subject.issues.filter((i) => i.tier !== null);
  const unstated = subject.issues.filter((i) => i.tier === null);
  const uncategorizedCount = subject.uncategorized.length;
  return (
    <article className="card stack" data-candidate-id={subject.candidate_id} data-testid="comparison-subject">
      <h3>{subject.name}</h3>
      <p className="label" data-testid="tally">
        {tallyLine(subject.tally)}
      </p>

      {ranked.length > 0 && <IssueList issues={ranked} evidence={evidence} />}
      {unstated.length > 0 && (
        <div>
          <h4>Importance not stated</h4>
          <IssueList issues={unstated} evidence={evidence} />
        </div>
      )}

      <PointList title="Where you align" points={subject.alignment_points} />
      <PointList title="Where you differ" points={subject.difference_points} />

      {subject.not_answered.length > 0 && (
        <div>
          <h4>You answered Not sure</h4>
          <p className="hint">
            The sources cover these topics, but you answered Not sure. <Link href="/profile">Edit your answers</Link>
          </p>
          <TopicList ids={subject.not_answered} />
        </div>
      )}
      {subject.not_in_research.length > 0 && (
        <div>
          <h4>Sources did not cover this</h4>
          <p className="hint">These are among your most important topics, but the sources say nothing about them here.</p>
          <TopicList ids={subject.not_in_research} />
        </div>
      )}
      {uncategorizedCount > 0 && (
        <div>
          <h4>Not matched to a survey topic</h4>
          <p className="hint">
            {uncategorizedCount === 1
              ? "1 research item could not be matched to a survey topic. It is listed below and excluded from the topic count."
              : `${uncategorizedCount} research items could not be matched to a survey topic. They are listed below and excluded from the topic count.`}
          </p>
          <ul>
            {subject.uncategorized.map((entry) => (
              <li key={entry.label + entry.claim_ids.join()}>
                <p className="label">{entry.label}</p>
                <Citations claimIds={entry.claim_ids} evidence={evidence} />
              </li>
            ))}
          </ul>
        </div>
      )}

      <p data-testid="narrative">{subject.narrative}</p>
    </article>
  );
}

/** "3 of 5 topics could be compared: 2 match, 1 differs." Counts only, never a percentage or verdict. */
export function tallyLine(tally: ComparisonTally): string {
  if (tally.compared === 0) {
    return tally.unclear > 0
      ? `None of your topics could be compared. ${count(tally.unclear, "topic is", "topics are")} unclear.`
      : "None of your topics could be compared.";
  }
  const parts = [
    tally.matches > 0 && `${tally.matches} ${tally.matches === 1 ? "matches" : "match"}`,
    tally.differs > 0 && `${tally.differs} ${tally.differs === 1 ? "differs" : "differ"}`,
    tally.mixed > 0 && `${tally.mixed} ${tally.mixed === 1 ? "is" : "are"} mixed`,
  ].filter(Boolean);
  const line = `${tally.compared} of ${tally.total} topics could be compared: ${parts.join(", ")}.`;
  return tally.unclear > 0 ? `${line} ${count(tally.unclear, "topic is", "topics are")} unclear.` : line;
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

function IssueList({ issues, evidence }: { issues: ComparisonIssue[]; evidence: Evidence }) {
  return (
    <ul className="stack" data-testid="issues">
      {issues.map((issue) => (
        <li key={issue.topic_id} data-topic-id={issue.topic_id}>
          <p className="label">
            {TOPIC_NAMES[issue.topic_id] ?? issue.topic_id}{" "}
            <span className={`badge badge-${issue.alignment}`} data-testid="badge">
              {BADGES[issue.alignment]}
            </span>
          </p>
          <p className="hint">{issue.contest_detail}</p>
          <p>{issue.explanation}</p>
          <Citations claimIds={issue.claim_ids} evidence={evidence} />
        </li>
      ))}
    </ul>
  );
}

function Citations({ claimIds, evidence }: { claimIds: string[]; evidence: Evidence }) {
  const claims = claimIds.map((id) => evidence.claims.get(id)).filter((c): c is ResearchClaim => !!c);
  if (claims.length === 0) return null;
  return (
    <details>
      <summary>Sources ({claims.length})</summary>
      <ul>
        {claims.map((claim) => (
          <li key={claim.id}>
            <p>{claim.text}</p>
            <ul>
              {claim.citations.map((citation, index) => {
                const source = evidence.sources.get(citation.source_id);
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
          </li>
        ))}
      </ul>
    </details>
  );
}

function PointList({ title, points }: { title: string; points: string[] }) {
  if (points.length === 0) return null;
  return (
    <div>
      <h4>{title}</h4>
      <ul>
        {points.map((point) => (
          <li key={point}>{point}</li>
        ))}
      </ul>
    </div>
  );
}

function TopicList({ ids }: { ids: string[] }) {
  return (
    <ul>
      {ids.map((id) => (
        <li key={id}>{TOPIC_NAMES[id] ?? id}</li>
      ))}
    </ul>
  );
}
