"use client";

import { Fragment, useRef, useState } from "react";
import { topicById } from "@/lib/content";
import {
  describeTimeline,
  moveColumn,
  place,
  swapColumns,
  unplace,
  type DropTarget,
  type TimelineState,
} from "@/lib/timeline";

interface Props {
  state: TimelineState;
  onChange: (next: TimelineState) => void;
}

type Drag = { kind: "card"; id: string } | { kind: "row"; index: number };

export function Timeline({ state, onChange }: Props) {
  const dragging = useRef<Drag | null>(null);
  const [active, setActive] = useState<Drag | null>(null);
  const [over, setOver] = useState<string | null>(null);

  function startDrag(drag: Drag) {
    dragging.current = drag;
    setActive(drag);
  }

  function endDrag() {
    dragging.current = null;
    setActive(null);
    setOver(null);
  }

  function takeDrag(event: React.DragEvent): Drag | null {
    const transferred = event.dataTransfer?.getData("text/plain");
    const drag = dragging.current ?? (transferred ? { kind: "card" as const, id: transferred } : null);
    endDrag();
    return drag;
  }

  function drop(event: React.DragEvent, target: DropTarget) {
    event.preventDefault();
    const drag = takeDrag(event);
    if (!drag) return;
    if (drag.kind === "card") onChange(place(state, drag.id, target));
    else if (target.kind === "gap") onChange(moveColumn(state, drag.index, target.index));
    else onChange(swapColumns(state, drag.index, target.index));
  }

  function dropOnTray(event: React.DragEvent) {
    event.preventDefault();
    const drag = takeDrag(event);
    if (drag?.kind === "card") onChange(unplace(state, drag.id));
  }

  function allowDrop(event: React.DragEvent, key: string) {
    event.preventDefault();
    setOver(key);
  }

  function card(id: string) {
    const isDragging = active?.kind === "card" && active.id === id;
    return (
      <li
        key={id}
        className={`topic-card${isDragging ? " is-dragging" : ""}`}
        data-testid={`card-${id}`}
        draggable
        onDragStart={(event) => {
          event.stopPropagation();
          startDrag({ kind: "card", id });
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
  const rootClass = ["timeline", active && "dragging", active?.kind === "row" && "dragging-row"].filter(Boolean).join(" ");

  return (
    <div className={rootClass}>
      <h3>Not placed yet</h3>
      <ul
        className={`tray${over === "tray" ? " over" : ""}`}
        data-testid="tray"
        aria-label="Issues not placed yet"
        onDragOver={(event) => {
          if (dragging.current?.kind !== "row") allowDrop(event, "tray");
        }}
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
          {state.columns.map((column, index) => {
            const isDragging = active?.kind === "row" && active.index === index;
            return (
              <Fragment key={column.join("|")}>
                <li
                  className={`column${over === `col-${index}` ? " over" : ""}${isDragging ? " is-dragging" : ""}`}
                  data-testid={`column-${index}`}
                  onDragOver={(event) => allowDrop(event, `col-${index}`)}
                  onDragLeave={() => setOver(null)}
                  onDrop={(event) => drop(event, { kind: "column", index })}
                >
                  <span
                    className="row-handle"
                    data-testid={`row-handle-${index}`}
                    title="Drag to move this row"
                    aria-hidden="true"
                    draggable
                    onDragStart={(event) => {
                      startDrag({ kind: "row", index });
                      event.dataTransfer?.setData("application/x-kyv-row", "");
                      const row = event.currentTarget.parentElement;
                      if (row) event.dataTransfer?.setDragImage(row, 12, 12);
                    }}
                    onDragEnd={endDrag}
                  />
                  <ul>
                    {column.map((id) => card(id))}
                    <li className="slot tie-slot" aria-hidden="true">
                      Drop here to tie
                    </li>
                  </ul>
                </li>
                {gap(index + 1)}
              </Fragment>
            );
          })}
        </ol>
      </div>
      <p className="hint">
        Drag issues onto the track. Issues in the same row count as equally important. Issues left in Not placed yet
        count as not sure. Drag an issue back to the top area to remove it from the track. Drag a row by its dots on the
        left to move the whole row.
      </p>
      <ul className="timeline-feedback" data-testid="timeline-feedback" aria-live="polite">
        {feedback.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}
