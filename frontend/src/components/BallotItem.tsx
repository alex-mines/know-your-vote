"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import type { BallotTitleTable, Contest } from "@/lib/types";

interface Props {
  contest: Contest;
  saved: boolean;
  researched: boolean;
  onToggleSave: () => void;
}

// One ballot item (BALLOTVIEW_SPEC.md section 8.3). Official text only, and every candidate has the same
// layout (section 11). The title link is stretched over the card so that clicking the item opens the detail
// view; the buttons sit above it, so they are not inside the link and do not navigate.
export function BallotItem({ contest, saved, researched, onToggleSave }: Props) {
  return (
    <li className="card ballot-item">
      <h3>
        <Link href={`/ballot/${contest.id}`} className="item-link">
          {contest.title}
        </Link>
      </h3>
      {researched && <span className="badge">Researched</span>}
      {contest.type === "candidate" ? (
        <ul className="candidates">
          {contest.candidates.map((candidate) => (
            <li key={candidate.id}>
              {candidate.running_mate ? `${candidate.name} and ${candidate.running_mate}` : candidate.name}
              {", "}
              {candidate.party}
            </li>
          ))}
        </ul>
      ) : (
        <BallotTitle text={contest.ballot_title ?? ""} table={contest.ballot_title_table} />
      )}
      <button type="button" className="above-link" aria-pressed={saved} aria-label={`Save ${contest.title}`} onClick={onToggleSave}>
        {saved ? "Saved" : "Save"}
      </button>
    </li>
  );
}

/** The official ballot title, clamped to three lines. The full text is always in the page. */
function BallotTitle({ text, table }: { text: string; table: BallotTitleTable | null }) {
  const id = useId();
  const ref = useRef<HTMLParagraphElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(true);

  useEffect(() => {
    const element = ref.current;
    if (!element || expanded) return;
    // A height of 0 means nothing was laid out (hidden, or no layout engine): keep the toggle.
    const measure = () =>
      setOverflows(element.clientHeight === 0 || element.scrollHeight > element.clientHeight + 1);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [expanded, text]);

  return (
    <>
      <p id={id} ref={ref} className={expanded ? "ballot-title" : "ballot-title clamped"}>
        {text}
      </p>
      {overflows && (
        <button type="button" className="above-link" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show less" : "Show full title"}
        </button>
      )}
      {/* Part of the official title, so it is always shown with it (section 5.1, rule 7). */}
      {table && <TitleTable table={table} />}
    </>
  );
}

export function TitleTable({ table }: { table: BallotTitleTable }) {
  return (
    <div className="table-scroll above-link">
      <table>
        <caption>{table.caption}</caption>
        <thead>
          <tr>
            {table.columns.map((column) => (
              <th key={column} scope="col">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r}>
              {row.map((cell, c) => (
                <td key={c}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {table.note && <p className="hint">{table.note}</p>}
    </div>
  );
}
