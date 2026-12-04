import { TOPICS, topicById } from "./content";
import { joinNames } from "./text";

export interface TimelineState {
  columns: string[][];
  tray: string[];
}

export type DropTarget =
  | { kind: "column"; index: number }
  | { kind: "gap"; index: number };

const order = new Map(TOPICS.map((t, i) => [t.id, i]));

function byContentOrder(ids: string[]): string[] {
  return [...ids].sort((a, b) => order.get(a)! - order.get(b)!);
}

export function initTimeline(shownIds: string[], tiers: Record<string, number>): TimelineState {
  const shown = new Set(shownIds);
  const placed = shownIds.filter((id) => typeof tiers[id] === "number");
  const tierValues = [...new Set(placed.map((id) => tiers[id]))].sort((a, b) => a - b);
  const columns = tierValues.map((tier) => byContentOrder(placed.filter((id) => tiers[id] === tier)));
  const tray = byContentOrder([...shown].filter((id) => !placed.includes(id)));
  return { columns, tray };
}

export function columnsToTiers(columns: string[][]): Record<string, number> {
  const tiers: Record<string, number> = {};
  columns.filter((c) => c.length > 0).forEach((column, index) => {
    for (const id of column) tiers[id] = index + 1;
  });
  return tiers;
}

export function reconcile(state: TimelineState, shownIds: string[]): TimelineState {
  const shown = new Set(shownIds);
  const columns = state.columns.map((c) => c.filter((id) => shown.has(id))).filter((c) => c.length > 0);
  const known = new Set([...columns.flat(), ...state.tray.filter((id) => shown.has(id))]);
  const tray = byContentOrder([...state.tray.filter((id) => shown.has(id)), ...shownIds.filter((id) => !known.has(id))]);
  return { columns, tray: [...new Set(tray)] };
}

function locate(state: TimelineState, id: string): number {
  return state.columns.findIndex((c) => c.includes(id));
}

function detach(state: TimelineState, id: string): { columns: string[][]; tray: string[]; sourceIndex: number } {
  const sourceIndex = locate(state, id);
  const columns = state.columns.map((c) => c.filter((x) => x !== id));
  const tray = state.tray.filter((x) => x !== id);
  return { columns, tray, sourceIndex };
}

export function place(state: TimelineState, id: string, target: DropTarget): TimelineState {
  const { columns, tray, sourceIndex } = detach(state, id);
  const sourceEmptied = sourceIndex !== -1 && columns[sourceIndex].length === 0;
  if (target.kind === "column") {
    if (sourceEmptied && sourceIndex === target.index) return state;
    let index = target.index;
    if (sourceEmptied && sourceIndex < index) index -= 1;
    const next = columns.filter((c, i) => !(sourceEmptied && i === sourceIndex));
    next[index] = [...next[index], id];
    return { columns: next, tray };
  }
  let index = target.index;
  if (sourceEmptied && sourceIndex < index) index -= 1;
  const next = columns.filter((c, i) => !(sourceEmptied && i === sourceIndex));
  next.splice(Math.min(index, next.length), 0, [id]);
  return { columns: next, tray };
}

export function moveColumn(state: TimelineState, from: number, gapIndex: number): TimelineState {
  if (from < 0 || from >= state.columns.length) return state;
  const columns = [...state.columns];
  const [moved] = columns.splice(from, 1);
  columns.splice(gapIndex > from ? gapIndex - 1 : gapIndex, 0, moved);
  return { columns, tray: state.tray };
}

export function swapColumns(state: TimelineState, a: number, b: number): TimelineState {
  if (a === b || !state.columns[a] || !state.columns[b]) return state;
  const columns = [...state.columns];
  [columns[a], columns[b]] = [columns[b], columns[a]];
  return { columns, tray: state.tray };
}

export function unplace(state: TimelineState, id: string): TimelineState {
  const { columns, tray } = detach(state, id);
  return {
    columns: columns.filter((c) => c.length > 0),
    tray: byContentOrder([...tray, id]),
  };
}

export function describeTimeline(state: TimelineState): string[] {
  const names = (ids: string[]) => byContentOrder(ids).map((id) => topicById(id).name);
  const lines: string[] = [];
  const columns = state.columns.filter((c) => c.length > 0);
  const phrase = (ids: string[], superlative: string) =>
    `You place ${joinNames(names(ids))} as your ${superlative} ${ids.length === 1 ? "issue" : "issues"}.`;
  if (columns.length > 0) lines.push(phrase(columns[0], "most important"));
  if (columns.length > 1) lines.push(phrase(columns[columns.length - 1], "least important"));
  if (state.tray.length > 0) {
    const verb = state.tray.length === 1 ? "is" : "are";
    lines.push(`You are not sure how important ${joinNames(names(state.tray))} ${verb}.`);
  }
  return lines;
}
