import { describe, expect, it } from "vitest";
import {
  columnsToTiers, groupWith, initTimeline, isComplete, moveCard, place, placeAtEnd,
  reconcile, tierPosition, unplace, type TimelineState,
} from "../timeline";

const state = (columns: string[][], tray: string[] = []): TimelineState => ({ columns, tray });

describe("initTimeline", () => {
  it("rebuilds columns from tiers and puts unplaced topics in the tray in content order", () => {
    const result = initTimeline(["guns", "abortion", "taxes_spending", "education"], { guns: 2, abortion: 2, taxes_spending: 1 });
    expect(result.columns).toEqual([["taxes_spending"], ["abortion", "guns"]]);
    expect(result.tray).toEqual(["education"]);
  });

  it("closes gaps in stored tiers", () => {
    expect(initTimeline(["guns", "abortion"], { guns: 3, abortion: 7 }).columns).toEqual([["guns"], ["abortion"]]);
  });

  it("ignores tiers of topics that are not shown", () => {
    const result = initTimeline(["guns"], { guns: 1, abortion: 2 });
    expect(result.columns).toEqual([["guns"]]);
  });
});

describe("columnsToTiers", () => {
  it("assigns dense tiers starting at 1 and equal tiers within a column", () => {
    expect(columnsToTiers([["a", "b"], ["c"], ["d"]])).toEqual({ a: 1, b: 1, c: 2, d: 3 });
  });

  it("skips empty columns so tiers stay dense", () => {
    expect(columnsToTiers([["a"], [], ["b"]])).toEqual({ a: 1, b: 2 });
  });
});

describe("place", () => {
  it("drops into an existing column to tie", () => {
    const next = place(state([["a"], ["b"]], ["c"]), "c", { kind: "column", index: 1 });
    expect(next).toEqual(state([["a"], ["b", "c"]]));
  });

  it("drops into a gap to create a new tier", () => {
    const next = place(state([["a"], ["b"]], ["c"]), "c", { kind: "gap", index: 1 });
    expect(next).toEqual(state([["a"], ["c"], ["b"]]));
  });

  it("supports gaps at both ends", () => {
    expect(place(state([["a"]], ["c"]), "c", { kind: "gap", index: 0 }).columns).toEqual([["c"], ["a"]]);
    expect(place(state([["a"]], ["c"]), "c", { kind: "gap", index: 1 }).columns).toEqual([["a"], ["c"]]);
  });

  it("removes the source column when its last card leaves", () => {
    const next = place(state([["a"], ["b"], ["c"]]), "a", { kind: "column", index: 2 });
    expect(next.columns).toEqual([["b"], ["c", "a"]]);
  });

  it("adjusts gap index when the source column disappears before it", () => {
    const next = place(state([["a"], ["b"], ["c"]]), "a", { kind: "gap", index: 3 });
    expect(next.columns).toEqual([["b"], ["c"], ["a"]]);
  });

  it("dropping a lone card on its own column or adjacent gaps changes nothing", () => {
    const start = state([["a"], ["b"], ["c"]]);
    expect(place(start, "b", { kind: "column", index: 1 })).toEqual(start);
    expect(place(start, "b", { kind: "gap", index: 1 }).columns).toEqual(start.columns);
    expect(place(start, "b", { kind: "gap", index: 2 }).columns).toEqual(start.columns);
  });

  it("splits a card out of a shared column into its own tier", () => {
    const next = place(state([["a", "b"], ["c"]]), "b", { kind: "gap", index: 2 });
    expect(next.columns).toEqual([["a"], ["c"], ["b"]]);
  });

  it("placeAtEnd appends a new tier", () => {
    expect(placeAtEnd(state([["a"]], ["b"]), "b").columns).toEqual([["a"], ["b"]]);
  });
});

describe("keyboard moves", () => {
  it("swaps a lone card with its neighbor", () => {
    expect(moveCard(state([["a"], ["b"], ["c"]]), "b", "earlier").columns).toEqual([["b"], ["a"], ["c"]]);
    expect(moveCard(state([["a"], ["b"], ["c"]]), "b", "later").columns).toEqual([["a"], ["c"], ["b"]]);
  });

  it("does nothing at the ends", () => {
    const start = state([["a"], ["b"]]);
    expect(moveCard(start, "a", "earlier")).toEqual(start);
    expect(moveCard(start, "b", "later")).toEqual(start);
  });

  it("splits a card out of a tie to the requested side", () => {
    expect(moveCard(state([["a", "b"], ["c"]]), "b", "earlier").columns).toEqual([["b"], ["a"], ["c"]]);
    expect(moveCard(state([["a", "b"], ["c"]]), "a", "later").columns).toEqual([["b"], ["a"], ["c"]]);
  });

  it("groups with the neighbor tier and drops the empty one", () => {
    expect(groupWith(state([["a"], ["b"], ["c"]]), "b", "earlier").columns).toEqual([["a", "b"], ["c"]]);
    expect(groupWith(state([["a"], ["b"], ["c"]]), "b", "later").columns).toEqual([["a"], ["c", "b"]]);
  });

  it("group at the edge does nothing", () => {
    const start = state([["a"], ["b"]]);
    expect(groupWith(start, "a", "earlier")).toEqual(start);
  });
});

describe("tray and reconcile", () => {
  it("unplace returns a card to the tray in content order and removes empty tiers", () => {
    const next = unplace(state([["taxes_spending"], ["guns"]], ["abortion"]), "taxes_spending");
    expect(next.columns).toEqual([["guns"]]);
    expect(next.tray).toEqual(["taxes_spending", "abortion"]);
  });

  it("isComplete only when the tray is empty", () => {
    expect(isComplete(state([["a"]], ["b"]))).toBe(false);
    expect(isComplete(state([["a"]]))).toBe(true);
  });

  it("reports tier position for screen readers", () => {
    expect(tierPosition(state([["a"], ["b", "c"]]), "c")).toEqual({ tier: 2, total: 2 });
    expect(tierPosition(state([["a"]], ["b"]), "b")).toBeNull();
  });

  it("reconcile removes topics that stop being shown and trays newly shown ones", () => {
    const next = reconcile(state([["guns"], ["abortion"]], ["education"]), ["abortion", "education", "healthcare"]);
    expect(next.columns).toEqual([["abortion"]]);
    expect(next.tray).toEqual(["healthcare", "education"]);
  });

  it("reconcile keeps tiers dense after removing a whole column", () => {
    const next = reconcile(state([["guns"], ["abortion"]]), ["abortion"]);
    expect(columnsToTiers(next.columns)).toEqual({ abortion: 1 });
  });
});
