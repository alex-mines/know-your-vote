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
    <section className="card" aria-labelledby={`context-${item.id}`}>
      {progress && <p className="progress">{progress}</p>}
      <h2 id={`context-${item.id}`}>{item.text}</h2>
      <div className="row">
        <button type="button" aria-pressed={current === true} onClick={() => onAnswer(true)}>
          Yes
        </button>
        <button type="button" aria-pressed={current === false} onClick={() => onAnswer(false)}>
          No
        </button>
      </div>
      {onBack && (
        <div className="row">
          <button type="button" onClick={onBack}>
            Back
          </button>
        </div>
      )}
    </section>
  );
}
