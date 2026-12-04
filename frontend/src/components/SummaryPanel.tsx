"use client";

import { SUMMARY_DISCLAIMER } from "@/lib/content";
import { buildSummary, topicName } from "@/lib/summary";
import type { Answer, ProfileTopic } from "@/lib/types";
import { ViewsBreakdown } from "./ViewsBreakdown";
import { ViewsCompass } from "./ViewsCompass";

interface Props {
  answers: Answer[];
  topics: ProfileTopic[];
}

function Chips({ ids, muted = false }: { ids: string[]; muted?: boolean }) {
  return (
    <ul className="chips">
      {ids.map((id) => (
        <li key={id} className={`chip${muted ? " muted" : ""}`}>
          {topicName(id)}
        </li>
      ))}
    </ul>
  );
}

export function SummaryPanel({ answers, topics }: Props) {
  const view = buildSummary(answers, topics);
  return (
    <div className="stack" data-testid="summary">
      <div className="views">
        <ViewsCompass answers={answers} />
        <ViewsBreakdown answers={answers} />
      </div>
      <div className="summary-lists">
        <section>
          <h3>Top issues</h3>
          {view.topIssues.length === 0 ? (
            <p>No issues ranked.</p>
          ) : (
            <ol className="top-issues">
              {view.tiedGroups.map((group) => (
                <li key={group.join("|")}>
                  <Chips ids={group} />
                </li>
              ))}
            </ol>
          )}
          {view.topIssuesTied && <p className="hint">Several issues tied.</p>}
        </section>
        <section>
          <h3>Not sure</h3>
          {view.notSure.length === 0 ? <p>None.</p> : <Chips ids={view.notSure} muted />}
        </section>
        {view.importanceUnsure.length > 0 && (
          <section>
            <h3>Not sure how important</h3>
            <Chips ids={view.importanceUnsure} muted />
          </section>
        )}
      </div>
      <p className="hint">{SUMMARY_DISCLAIMER}</p>
    </div>
  );
}
