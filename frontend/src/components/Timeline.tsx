"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { topicById } from "@/lib/content";
import {
  groupWith, locate, moveCard, place, placeAtEnd, tierPosition, unplace,
  type DropTarget, type TimelineState,
} from "@/lib/timeline";

interface Props {
  state: TimelineState;
  onChange: (next: TimelineState) => void;
}

export function Timeline({ state, onChange }: Props) {
  const dragging = useRef<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const focusId = useRef<string | null>(null);

  useEffect(() => {
    if (focusId.current) {
      document.querySelector<HTMLElement>(`[data-topic-card="${focusId.current}"]`)?.focus();
      focusId.current = null;
    }
  });

  function change(next: TimelineState, id: string) {
    focusId.current = id;
    onChange(next);
  }

  function drop(event: React.DragEvent, target: DropTarget) {
    event.preventDefault();
    const id = dragging.current ?? event.dataTransfer?.getData("text/plain");
    dragging.current = null;
    setOver(null);
    if (id) onChange(place(state, id, target));
  }

  function allowDrop(event: React.DragEvent, key: string) {
    event.preventDefault();
    setOver(key);
  }

  function onKeyDown(event: React.KeyboardEvent, id: string) {
    if (locate(state, id) === -1) return;
    const earlier = event.key === "ArrowLeft" || event.key === "ArrowUp";
    const later = event.key === "ArrowRight" || event.key === "ArrowDown";
    if (!earlier && !later) return;
    event.preventDefault();
    change(moveCard(state, id, earlier ? "earlier" : "later"), id);
  }

  function card(id: string, placed: boolean) {
    const name = topicById(id).name;
    const position = tierPosition(state, id);
    const label = position ? `${name}, tier ${position.tier} of ${position.total}` : `${name}, not placed`;
    return (
      <li key={id} className="topic-card">
        <button
          type="button"
          className="topic-handle"
          data-topic-card={id}
          draggable
          aria-label={label}
          onDragStart={(event) => {
            dragging.current = id;
            event.dataTransfer?.setData("text/plain", id);
          }}
          onDragEnd={() => {
            dragging.current = null;
            setOver(null);
          }}
          onKeyDown={(event) => onKeyDown(event, id)}
        >
          {name}
        </button>
        {placed ? (
          <div className="card-actions">
            <button type="button" aria-label={`Move ${name} earlier`} onClick={() => change(moveCard(state, id, "earlier"), id)}>
              Earlier
            </button>
            <button type="button" aria-label={`Move ${name} later`} onClick={() => change(moveCard(state, id, "later"), id)}>
              Later
            </button>
            <button type="button" aria-label={`Group ${name} with earlier tier`} onClick={() => change(groupWith(state, id, "earlier"), id)}>
              Group with earlier
            </button>
            <button type="button" aria-label={`Group ${name} with later tier`} onClick={() => change(groupWith(state, id, "later"), id)}>
              Group with later
            </button>
            <button type="button" aria-label={`Remove ${name} from the track`} onClick={() => change(unplace(state, id), id)}>
              Remove
            </button>
          </div>
        ) : (
          <div className="card-actions">
            <button type="button" aria-label={`Place ${name} at the end of the track`} onClick={() => change(placeAtEnd(state, id), id)}>
              Place
            </button>
          </div>
        )}
      </li>
    );
  }

  const gap = (index: number) => (
    <li
      key={`gap-${index}`}
      className={`gap${over === `gap-${index}` ? " over" : ""}`}
      data-testid={`gap-${index}`}
      aria-hidden="true"
      onDragOver={(event) => allowDrop(event, `gap-${index}`)}
      onDragLeave={() => setOver(null)}
      onDrop={(event) => drop(event, { kind: "gap", index })}
    />
  );

  return (
    <div className="timeline">
      <h3>Not placed yet</h3>
      <ul className="tray" data-testid="tray" aria-label="Issues not placed yet">
        {state.tray.map((id) => card(id, false))}
      </ul>
      <div className="track-labels" aria-hidden="true">
        <span>Most important</span>
        <span>Least important</span>
      </div>
      <ol className="track" data-testid="track" aria-label="Issues from most important to least important">
        {state.columns.length === 0 && <li className="empty-track">Drag an issue here, or press Place.</li>}
        {gap(0)}
        {state.columns.map((column, index) => (
          <Fragment key={column.join("|")}>
            <li
              className={`column${over === `col-${index}` ? " over" : ""}`}
              data-testid={`column-${index}`}
              onDragOver={(event) => allowDrop(event, `col-${index}`)}
              onDragLeave={() => setOver(null)}
              onDrop={(event) => drop(event, { kind: "column", index })}
            >
              <ul>{column.map((id) => card(id, true))}</ul>
            </li>
            {gap(index + 1)}
          </Fragment>
        ))}
      </ol>
      <p className="hint">
        Issues in the same column count as equally important. Use the arrow keys on a focused issue to move it.
      </p>
    </div>
  );
}
