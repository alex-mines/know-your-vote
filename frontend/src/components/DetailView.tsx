"use client";

import Link from "next/link";
import { useState } from "react";
import { TitleTable } from "./BallotItem";
import { ChatLauncher } from "./ChatLauncher";
import { BalanceLine, LeanAttribution, SourceList, type SourceIndex, showsLean } from "./Citations";
import { ComparisonPanel } from "./ComparisonPanel";
import { ElectionBanner } from "./ElectionBanner";
import styles from "./DetailView.module.css";
import { contestsFor, getContest } from "@/lib/contests";
import { StorageUnavailableError, useProfile } from "@/lib/profileStore";
import { type ResearchCandidate, type ResearchMeasure, type ResearchParty, type ResearchResult, useResearch } from "@/lib/research";
import { BALLOT_ROUTE } from "@/lib/routing";
import { saveContest, unsaveContest, useSavedContests } from "@/lib/savedStore";
import type { Contest, ResearchClaim } from "@/lib/types";

// The Detail View for one contest (/ballot/{contest_id}, BALLOTVIEW_SPEC.md section 9). It shows the official
// text from the contest file, the stored research with citations, "How this fits you" (ComparisonPanel) and
// the chat (ChatPanel in a pop-up, RESEARCH_SPEC.md section 18, item 2). It never starts a research build and shows no
// election result. Every candidate gets the same layout, in research order, with no ranking.

export const NOT_FOUND = "We could not find this ballot item.";
export const COLLECTING = "We are still collecting sources for this contest. Check back soon.";
const SAVE_ERROR = "Your browser could not save your list. Free some storage space and try again.";

export function DetailView({ contestId }: { contestId: string }) {
  const contest = getContest(contestId);
  if (!contest) {
    return (
      <div className="stack">
        <BackLink />
        <h1>Ballot item not found</h1>
        <p role="alert" className="notice">
          {NOT_FOUND}
        </p>
      </div>
    );
  }
  return <Detail contest={contest} />;
}

function BackLink() {
  return (
    <p className={styles.back}>
      <Link href={BALLOT_ROUTE}>Back to your ballot</Link>
    </p>
  );
}

function Detail({ contest }: { contest: Contest }) {
  return (
    <div className={`stack ${styles.detail}`}>
      <BackLink />
      <header className={styles.header}>
        <h1>{contest.title}</h1>
        <SaveToggle contest={contest} />
      </header>
      <ElectionBanner />
      {/* Wide screens: official text and research on the left, "How this fits you" pinned on the right.
          Narrow screens: official text, then "How this fits you", then the research. */}
      <div className={styles.columns}>
        <div className={styles.official}>
          <OfficialText contest={contest} />
        </div>
        <div className={styles.fit}>
          <ComparisonPanel contestId={contest.id} showResearchSummary={false} />
        </div>
        <div className={styles.sources}>
          <ResearchSection contest={contest} />
        </div>
      </div>
      <ChatLauncher contestId={contest.id} contestTitle={contest.title} />
    </div>
  );
}

// ---------------------------------------------------------------- save toggle (same behavior as the list)

function SaveToggle({ contest }: { contest: Contest }) {
  const { profile } = useProfile();
  const saved = useSavedContests();
  const [error, setError] = useState<string | null>(null);
  const isSaved = saved.ids.includes(contest.id);
  // savedStore only keeps contests on the user's ballot (BALLOTVIEW_SPEC.md section 6, contract 3).
  const onBallot = !!profile && contestsFor(profile.location.districts).some((c) => c.id === contest.id);
  if (!onBallot) return <p className="hint">Not on your ballot</p>;

  function toggle() {
    try {
      if (isSaved) unsaveContest(contest.id);
      else saveContest(contest.id);
      setError(null);
    } catch (caught) {
      if (!(caught instanceof StorageUnavailableError)) throw caught;
      setError(SAVE_ERROR);
    }
  }

  return (
    <div className={styles.save}>
      <button type="button" aria-pressed={isSaved} aria-label={`Save ${contest.title}`} onClick={toggle} disabled={!saved.ready}>
        {isSaved ? "Saved" : "Save"}
      </button>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- official text (contest file)

function OfficialText({ contest }: { contest: Contest }) {
  return (
    <section className="panel stack" aria-labelledby="official-heading">
      <h2 id="official-heading">{contest.type === "candidate" ? "On the ballot" : "Ballot title"}</h2>
      {contest.type === "candidate" ? (
        <ul className={styles.plain} data-testid="ballot-candidates">
          {contest.candidates.map((candidate) => (
            <li key={candidate.id}>
              {candidate.running_mate ? `${candidate.name} and ${candidate.running_mate}` : candidate.name}
              {", "}
              {candidate.party}
            </li>
          ))}
        </ul>
      ) : (
        <>
          <p className={styles.ballotTitle}>{contest.ballot_title}</p>
          {contest.ballot_title_table && <TitleTable table={contest.ballot_title_table} />}
        </>
      )}
      {contest.official_urls.length > 0 && (
        <p className="hint">
          Official sources:{" "}
          {contest.official_urls.map((url, i) => (
            <span key={url}>
              {i > 0 && ", "}
              <a href={url} target="_blank" rel="noopener noreferrer">
                {hostOf(url)}
              </a>
            </span>
          ))}
        </p>
      )}
    </section>
  );
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

// ---------------------------------------------------------------- stored research

function ResearchSection({ contest }: { contest: Contest }) {
  const research = useResearch(contest.id);
  let body;
  if (research.status === "loading") body = <p className="hint">Loading the sources...</p>;
  else if (research.status === "missing") body = <p className="notice">{COLLECTING}</p>;
  else body = <Research result={research.result} />;
  return (
    <section className="panel stack" aria-labelledby="sources-heading" data-testid="research-section">
      <h2 id="sources-heading">What the sources say</h2>
      {body}
    </section>
  );
}

function Research({ result }: { result: ResearchResult }) {
  const sources: SourceIndex = new Map(result.sources.map((s) => [s.id, s]));
  return (
    <div className="stack">
      {result.measure && <Measure measure={result.measure} sources={sources} />}
      {result.candidate &&
        result.candidate.candidates.map((candidate) => (
          <Candidate key={candidate.candidate_id} candidate={candidate} sources={sources} />
        ))}
      {result.candidate && result.candidate.candidates.length === 0 && <p className="notice">{COLLECTING}</p>}
      <Conflicts result={result} sources={sources} />
      <Gaps result={result} />
      <BalanceLine balance={result.balance} testId="research-balance" />
      {showsLean(result.sources) && <LeanAttribution testId="research-attribution" />}
    </div>
  );
}

// Gaps and conflicts are part of the answer (RESEARCH_SPEC.md section 5, item 3), so they are always shown here,
// from the research, whether or not the comparison loads. The comparison panel leaves them out on this page.

/** Every claim in the result by ID: measure sections, supporters, opponents, candidate bios and positions. */
function claimIndex(result: ResearchResult): Map<string, ResearchClaim> {
  const claims: ResearchClaim[] = [];
  if (result.measure) {
    const m = result.measure;
    claims.push(...m.summary, ...m.yes_effect, ...m.no_effect, ...m.fiscal_impact, ...m.arguments_for, ...m.arguments_against);
    for (const party of [...m.supporters, ...m.opponents]) claims.push(...party.claims);
  }
  for (const candidate of result.candidate?.candidates ?? []) {
    claims.push(...candidate.bio);
    for (const position of candidate.positions) claims.push(...position.claims);
  }
  return new Map(claims.map((c) => [c.id, c]));
}

function Conflicts({ result, sources }: { result: ResearchResult; sources: SourceIndex }) {
  if (result.conflicts.length === 0) return null;
  const claims = claimIndex(result);
  return (
    <div data-testid="research-conflicts">
      <h3>Sources disagree</h3>
      <ul className={styles.claims}>
        {result.conflicts.map((conflict) => (
          <li key={conflict.about}>
            <p className="label">{conflict.about}</p>
            <ClaimList
              claims={conflict.claim_ids.map((id) => claims.get(id)).filter((c): c is ResearchClaim => !!c)}
              sources={sources}
            />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Gaps({ result }: { result: ResearchResult }) {
  if (result.gaps.length === 0) return null;
  return (
    <div data-testid="research-gaps">
      <h3>What the sources could not cover</h3>
      <ul className={styles.claims}>
        {result.gaps.map((gap) => (
          <li key={gap.about}>
            <p>{gap.about}</p>
            {gap.searched_for && <p className="hint">Searched for: {gap.searched_for}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

const MEASURE_SECTIONS: { key: keyof Pick<ResearchMeasure, "summary" | "yes_effect" | "no_effect" | "fiscal_impact" | "arguments_for" | "arguments_against">; label: string }[] = [
  { key: "summary", label: "What it does" },
  { key: "yes_effect", label: "A yes vote" },
  { key: "no_effect", label: "A no vote" },
  { key: "fiscal_impact", label: "Fiscal impact" },
  { key: "arguments_for", label: "Arguments for" },
  { key: "arguments_against", label: "Arguments against" },
];

function Measure({ measure, sources }: { measure: ResearchMeasure; sources: SourceIndex }) {
  return (
    <div className="stack">
      {MEASURE_SECTIONS.map(({ key, label }) => (
        <ClaimGroup key={key} title={label} claims={measure[key]} sources={sources} />
      ))}
      <div className={styles.pair}>
        <Parties title="Supporters" parties={measure.supporters} sources={sources} />
        <Parties title="Opponents" parties={measure.opponents} sources={sources} />
      </div>
      {measure.full_text_url && (
        <p>
          <a href={measure.full_text_url} target="_blank" rel="noopener noreferrer">
            Full text of the measure
          </a>
        </p>
      )}
    </div>
  );
}

function Parties({ title, parties, sources }: { title: string; parties: ResearchParty[]; sources: SourceIndex }) {
  return (
    <div>
      <h3>{title}</h3>
      {parties.length === 0 ? (
        <p className="hint">The sources name none.</p>
      ) : (
        <ul className={styles.plain}>
          {parties.map((party) => (
            <li key={party.name}>
              <p className="label">{party.name}</p>
              <ClaimList claims={party.claims} sources={sources} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Candidate({ candidate, sources }: { candidate: ResearchCandidate; sources: SourceIndex }) {
  const details = [candidate.party, candidate.incumbent ? "Incumbent" : null].filter(Boolean).join(", ");
  return (
    <article className="card stack" data-candidate-id={candidate.candidate_id} data-testid="research-candidate">
      <h3>{candidate.name}</h3>
      {details && <p className="hint">{details}</p>}
      {candidate.website && (
        <p>
          <a href={candidate.website} target="_blank" rel="noopener noreferrer">
            Campaign website
          </a>
        </p>
      )}
      <ClaimGroup title="Background" claims={candidate.bio} sources={sources} level={4} />
      {candidate.positions.length === 0 ? (
        <p className="hint">The sources list no positions for this candidate.</p>
      ) : (
        candidate.positions.map((position) => (
          <ClaimGroup key={position.issue_label} title={position.issue_label} claims={position.claims} sources={sources} level={4} />
        ))
      )}
    </article>
  );
}

function ClaimGroup({ title, claims, sources, level = 3 }: { title: string; claims: ResearchClaim[]; sources: SourceIndex; level?: 3 | 4 }) {
  if (claims.length === 0) return null;
  const Heading = level === 3 ? "h3" : "h4";
  return (
    <div>
      <Heading>{title}</Heading>
      <ClaimList claims={claims} sources={sources} />
    </div>
  );
}

function ClaimList({ claims, sources }: { claims: ResearchClaim[]; sources: SourceIndex }) {
  return (
    <ul className={styles.claims}>
      {claims.map((claim) => (
        <li key={claim.id}>
          <p>{claim.text}</p>
          {claim.citations.length > 0 && (
            <details>
              <summary>Sources ({claim.citations.length})</summary>
              <SourceList claim={claim} sources={sources} />
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}
