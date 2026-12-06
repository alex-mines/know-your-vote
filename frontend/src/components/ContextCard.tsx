"use client";

import type { ContextItem } from "@/lib/types";

interface Props {
  item: ContextItem;
  current: boolean | null | undefined;
  progress?: string;
  onAnswer: (value: boolean) => void;
  onBack?: () => void;
}

export function ContextCard({ item, current, progress, onAnswer, onBack }: Props) {
  return (
    <section className="card statement-card" aria-labelledby={`context-${item.id}`}>
      <div className="statement-top">
        {onBack && (
          <button type="button" className="link-button back-link" onClick={onBack}>
            Back
          </button>
        )}
        <span className="chip topic-chip">About you</span>
        {progress && <p className="progress">{progress}</p>}
      </div>
      <h2 id={`context-${item.id}`} className="statement-text">
        {item.text}
      </h2>
      <div className="choices">
        {(
          [
            [true, "Yes"],
            [false, "No"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={label}
            type="button"
            className={`choice${current === value ? " selected" : ""}`}
            aria-pressed={current === value}
            onClick={() => onAnswer(value)}
          >
            {label}
          </button>
        ))}
      </div>
    </section>
  );
}
