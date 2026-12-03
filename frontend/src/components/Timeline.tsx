"use client";

import { Fragment, useRef, useState } from "react";
import { topicById } from "@/lib/content";
import { describeTimeline, place, unplace, type DropTarget, type TimelineState } from "@/lib/timeline";

interface Props {
  state: TimelineState;
  onChange: (next: TimelineState) => void;
}

export function Timeline({ state, onChange }: Props) {
  const dragging = useRef<string | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);

  function endDrag() {
    dragging.current = null;
    setDraggingId(null);
    setOver(null);
  }

  function draggedId(event: React.DragEvent): string | null | undefined {
    const id = dragging.current ?? event.dataTransfer?.getData("text/plain");
    endDrag();
    return id;
  }

  function drop(event: React.DragEvent, target: DropTarget) {
    event.preventDefault();
    const id = draggedId(event);
    if (id) onChange(place(state, id, target));
  }

  function dropOnTray(event: React.DragEvent) {
    event.preventDefault();
    const id = draggedId(event);
    if (id) onChange(unplace(state, id));
  }

  function allowDrop(event: React.DragEvent, key: string) {
    event.preventDefault();
    setOver(key);
  }

  function card(id: string) {
    return (
      <li
        key={id}
        className={`topic-card${draggingId === id ? " is-dragging" : ""}`}
        data-testid={`card-${id}`}
        draggable
        onDragStart={(event) => {
          dragging.current = id;
          setDraggingId(id);
          event.dataTransfer?.setData("text/plain", id);
        }}
        onDragEnd={endDrag}
      >
        <span className="card-name">{topicById(id).name}</span>
      </li>
    );
  }

  const gap = (index: number) => {
    const isEnd = index === state.columns.length;
    return (
      <li
        key={`gap-${index}`}
        className={`${isEnd ? "end-slot" : "gap"}${over === `gap-${index}` ? " over" : ""}`}
        data-testid={`gap-${index}`}
        onDragOver={(event) => allowDrop(event, `gap-${index}`)}
        onDragLeave={() => setOver(null)}
        onDrop={(event) => drop(event, { kind: "gap", index })}
      >
        {isEnd && <span className="slot">{index === 0 ? "Drag an issue here" : "New row"}</span>}
      </li>
    );
  };

  const feedback = describeTimeline(state);

  return (
    <div className={`timeline${draggingId ? " dragging" : ""}`}>
      <h3>Not placed yet</h3>
      <ul
        className={`tray${over === "tray" ? " over" : ""}`}
        data-testid="tray"
        aria-label="Issues not placed yet"
        onDragOver={(event) => allowDrop(event, "tray")}
        onDragLeave={() => setOver(null)}
        onDrop={dropOnTray}
      >
        {state.tray.map((id) => card(id))}
      </ul>
      <div className="track-wrap">
        <div className="track-axis" aria-hidden="true">
          <span>Most important</span>
          <span className="axis-line" />
          <span>Least important</span>
        </div>
        <ol className="track" data-testid="track" aria-label="Issues from most important to least important">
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
                <ul>
                  {column.map((id) => card(id))}
                  <li className="slot tie-slot" aria-hidden="true">
                    Drop here to tie
                  </li>
                </ul>
              </li>
              {gap(index + 1)}
            </Fragment>
          ))}
        </ol>
      </div>
      <p className="hint">
        Drag issues onto the track. Issues in the same row count as equally important. Issues left in Not placed yet
        count as not sure. Drag an issue back to the top area to remove it from the track.
      </p>
      <ul className="timeline-feedback" data-testid="timeline-feedback" aria-live="polite">
        {feedback.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}
