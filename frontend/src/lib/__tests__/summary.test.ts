import { describe, expect, it } from "vitest";
import { buildSummary, axisSentence, summaryFromInputs, topicLean } from "../summary";
import { computeTopics } from "../scoring";
import { allConservative, allLiberal, answersFrom } from "./helpers";

const FORBIDDEN = /\b(should vote|you should|we recommend|best choice|vote (yes|no)|recommend)\b/i;

describe("axis sentences", () => {
  it("describes a conservative lean and names driving topics", () => {
    const text = axisSentence(allConservative(), "fiscal");
    expect(text).toContain("You lean strongly conservative on fiscal issues.");
    expect(text).toContain("taxes and state spending");
  });

  it("describes a liberal lean for social issues", () => {
    expect(axisSentence(allLiberal(), "social")).toContain("liberal on social issues");
  });

  it("keeps acronyms in topic names when it lowercases them", () => {
    const text = axisSentence(answersFrom({ s16: 2, s17: -2 }), "social");
    expect(text).toContain("on social issues. Your answers pointed that way on gender and LGBTQ issues.");
  });

  it("describes mixed answers", () => {
    const answers = answersFrom({ s10: 2, s11: 2 });
    expect(axisSentence(answers, "social")).toContain("Your social answers were mixed");
  });

  it("describes missing data", () => {
    expect(axisSentence(answersFrom({}), "fiscal")).toBe("There were not enough answers to describe your fiscal views.");
  });

  it("only names topics that pushed in the same direction as the lean", () => {
    const answers = answersFrom({ s01: 2, s02: 2, s03: -2, s04: 2, s08: 2, s09: -2 });
    const text = axisSentence(answers, "fiscal");
    expect(text).toContain("You lean conservative on fiscal issues.");
    expect(text).toContain("taxes and state spending");
    expect(text).not.toContain("public education");
  });

  it("never gives voting advice", () => {
    for (const answers of [allConservative(), allLiberal(), answersFrom({ s10: 1 })]) {
      for (const axis of ["fiscal", "social"] as const) expect(axisSentence(answers, axis)).not.toMatch(FORBIDDEN);
    }
  });
});

describe("summary view", () => {
  it("lists top issues in tier order with ties grouped and unsure topics as not sure", () => {
    const answers = answersFrom({ s14: 1, s15: 1, s10: 1, s11: 1, s01: 1, s02: 1, s03: 1 });
    const view = buildSummary(answers, computeTopics(answers, { guns: 1, abortion: 1, taxes_spending: 2 }));
    expect(view.topIssues).toEqual(["abortion", "guns", "taxes_spending"]);
    expect(view.tiedGroups).toEqual([["abortion", "guns"], ["taxes_spending"]]);
    expect(view.notSure).toContain("education");
    expect(view.notSure).not.toContain("guns");
    expect(view.topIssuesTied).toBe(false);
  });

  it("flags several tied issues beyond five", () => {
    const answers = answersFrom({}, 1);
    const tiers = Object.fromEntries(computeTopics(answers, {}).map((t) => [t.topic_id, 1]));
    const view = summaryFromInputs(answers, tiers);
    expect(view.topIssues).toHaveLength(5);
    expect(view.topIssuesTied).toBe(true);
  });
});

describe("topicLean", () => {
  it("is -1 for all liberal and +1 for all conservative answers", () => {
    expect(topicLean(allLiberal(), "taxes_spending")).toBe(-1);
    expect(topicLean(allConservative(), "taxes_spending")).toBe(1);
  });

  it("averages signed answers and respects statement direction", () => {
    expect(topicLean(answersFrom({ s01: 1 }), "taxes_spending")).toBe(0.5);
    expect(topicLean(answersFrom({ s03: 2 }), "taxes_spending")).toBe(-1);
    expect(topicLean(answersFrom({ s01: 2, s03: 2 }), "taxes_spending")).toBe(0);
  });

  it("is null when the topic has no answers", () => {
    expect(topicLean(answersFrom({}), "guns")).toBeNull();
  });
});
