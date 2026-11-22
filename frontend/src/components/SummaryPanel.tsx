"use client";

import { SUMMARY_DISCLAIMER } from "@/lib/content";
import { axisLabel, computeAxis } from "@/lib/scoring";
import { buildSummary, topicName } from "@/lib/summary";
import type { Answer, ProfileTopic } from "@/lib/types";

interface Props {
  answers: Answer[];
  topics: ProfileTopic[];
}

export function SummaryPanel({ answers, topics }: Props) {
  const view = buildSummary(answers, topics);
  const fiscal = computeAxis(answers, "fiscal");
  const social = computeAxis(answers, "social");
  return (
    <div className="stack" data-testid="summary">
      <section>
        <h3>Fiscal views</h3>
        <p className="label">{axisLabel(fiscal.score)}</p>
        <p>{view.fiscal}</p>
      </section>
      <section>
        <h3>Social views</h3>
        <p className="label">{axisLabel(social.score)}</p>
        <p>{view.social}</p>
      </section>
      <section>
        <h3>Top issues</h3>
        {view.topIssues.length === 0 ? (
          <p>No issues ranked.</p>
        ) : (
          <ol className="top-issues">
            {view.tiedGroups.map((group) => (
              <li key={group.join("|")}>{group.map(topicName).join(" and ")}</li>
            ))}
          </ol>
        )}
        {view.topIssuesTied && <p className="hint">Several issues tied.</p>}
      </section>
      <section>
        <h3>Not sure</h3>
        {view.notSure.length === 0 ? <p>None.</p> : <p>{view.notSure.map(topicName).join(", ")}</p>}
      </section>
      {view.importanceUnsure.length > 0 && (
        <section>
          <h3>Not sure how important</h3>
          <p>{view.importanceUnsure.map(topicName).join(", ")}</p>
        </section>
      )}
      <p className="hint">{SUMMARY_DISCLAIMER}</p>
    </div>
  );
}
