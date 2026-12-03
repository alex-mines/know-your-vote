import { describe, expect, it } from "vitest";
import {
  columnsToTiers,
  describeTimeline,
  initTimeline,
  moveColumn,
  place,
  reconcile,
  swapColumns,
  unplace,
  type TimelineState,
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

});

describe("tray and reconcile", () => {
  it("unplace returns a card to the tray in content order and removes empty tiers", () => {
    const next = unplace(state([["taxes_spending"], ["guns"]], ["abortion"]), "taxes_spending");
    expect(next.columns).toEqual([["guns"]]);
    expect(next.tray).toEqual(["taxes_spending", "abortion"]);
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

describe("describeTimeline", () => {
  it("is empty when nothing is placed and nothing is in the tray", () => {
    expect(describeTimeline({ columns: [], tray: [] })).toEqual([]);
  });

  it("names a single most important issue", () => {
    expect(describeTimeline({ columns: [["guns"]], tray: [] })).toEqual([
      "You place Gun policy as your most important issue.",
    ]);
  });

  it("uses the plural for a tied top tier and names the least important tier", () => {
    const lines = describeTimeline({ columns: [["taxes_spending", "guns"], ["abortion"], ["education"]], tray: [] });
    expect(lines).toEqual([
      "You place Taxes and state spending and Gun policy as your most important issues.",
      "You place Public education as your least important issue.",
    ]);
  });

  it("joins three or more names with commas and a final and", () => {
    const lines = describeTimeline({ columns: [["taxes_spending", "healthcare", "guns"], ["abortion", "education"]], tray: [] });
    expect(lines[0]).toBe("You place Taxes and state spending, Health care and Gun policy as your most important issues.");
    expect(lines[1]).toBe("You place Public education and Abortion access as your least important issues.");
  });

  it("says nothing about least important when there is only one column", () => {
    expect(describeTimeline({ columns: [["guns", "abortion"]], tray: [] })).toHaveLength(1);
  });

  it("reports issues left in the tray as not sure", () => {
    expect(describeTimeline({ columns: [], tray: ["guns"] })).toEqual(["You are not sure how important Gun policy is."]);
    expect(describeTimeline({ columns: [["education"]], tray: ["guns", "abortion"] })).toEqual([
      "You place Public education as your most important issue.",
      "You are not sure how important Abortion access and Gun policy are.",
    ]);
  });
});

describe("moveColumn", () => {
  const start = state([["a", "b"], ["c"], ["d"]], ["e"]);

  it("moves a whole column down to a later gap", () => {
    expect(moveColumn(start, 0, 2)).toEqual(state([["c"], ["a", "b"], ["d"]], ["e"]));
    expect(moveColumn(start, 0, 3)).toEqual(state([["c"], ["d"], ["a", "b"]], ["e"]));
  });

  it("moves a whole column up to an earlier gap", () => {
    expect(moveColumn(start, 2, 0)).toEqual(state([["d"], ["a", "b"], ["c"]], ["e"]));
  });

  it("leaves the order alone when dropped in a gap next to itself", () => {
    expect(moveColumn(start, 1, 1).columns).toEqual(start.columns);
    expect(moveColumn(start, 1, 2).columns).toEqual(start.columns);
  });

  it("ignores a column index that does not exist", () => {
    expect(moveColumn(start, 5, 0)).toBe(start);
  });
});

describe("swapColumns", () => {
  it("swaps two whole columns and keeps the tray", () => {
    expect(swapColumns(state([["a", "b"], ["c"], ["d"]], ["e"]), 0, 2)).toEqual(state([["d"], ["c"], ["a", "b"]], ["e"]));
  });

  it("returns the same state for the same column or a missing one", () => {
    const start = state([["a"], ["b"]]);
    expect(swapColumns(start, 1, 1)).toBe(start);
    expect(swapColumns(start, 0, 4)).toBe(start);
  });
});
