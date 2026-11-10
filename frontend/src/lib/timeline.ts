import { TOPICS } from "./content";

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

export function isComplete(state: TimelineState): boolean {
  return state.tray.length === 0;
}

export function locate(state: TimelineState, id: string): number {
  return state.columns.findIndex((c) => c.includes(id));
}

export function tierPosition(state: TimelineState, id: string): { tier: number; total: number } | null {
  const index = locate(state, id);
  return index === -1 ? null : { tier: index + 1, total: state.columns.length };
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

export function placeAtEnd(state: TimelineState, id: string): TimelineState {
  return place(state, id, { kind: "gap", index: state.columns.length });
}

export function moveCard(state: TimelineState, id: string, direction: "earlier" | "later"): TimelineState {
  const index = locate(state, id);
  if (index === -1) return state;
  const column = state.columns[index];
  const step = direction === "earlier" ? -1 : 1;
  if (column.length > 1) {
    const columns = state.columns.map((c) => [...c]);
    columns[index] = column.filter((x) => x !== id);
    columns.splice(direction === "earlier" ? index : index + 1, 0, [id]);
    return { ...state, columns };
  }
  const neighbor = index + step;
  if (neighbor < 0 || neighbor >= state.columns.length) return state;
  const columns = state.columns.map((c) => [...c]);
  [columns[index], columns[neighbor]] = [columns[neighbor], columns[index]];
  return { ...state, columns };
}

export function groupWith(state: TimelineState, id: string, direction: "earlier" | "later"): TimelineState {
  const index = locate(state, id);
  const neighbor = index + (direction === "earlier" ? -1 : 1);
  if (index === -1 || neighbor < 0 || neighbor >= state.columns.length) return state;
  return place(state, id, { kind: "column", index: neighbor });
}

export function unplace(state: TimelineState, id: string): TimelineState {
  const { columns, tray } = detach(state, id);
  return {
    columns: columns.filter((c) => c.length > 0),
    tray: byContentOrder([...tray, id]),
  };
}
