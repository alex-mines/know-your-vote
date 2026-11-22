import { describe, expect, it } from "vitest";
import { STATEMENTS, TOPICS } from "../content";
import {
  axisLabel,
  buildProfile,
  computeAxis,
  computeProfileHash,
  computeTopics,
  selectTopIssues,
  shownTopicIds,
} from "../scoring";
import type { ProfileTopic, Stance } from "../types";
import { LOCATION, allConservative, allLiberal, answersFrom } from "./helpers";

const topic = (id: string, tier: number | null): ProfileTopic => ({
  topic_id: id, answered_count: tier === null ? 0 : 1, stance: tier === null ? null : 1,
  stance_label: tier === null ? null : "agree", unsure: tier === null, tier,
});

describe("axis scoring", () => {
  it("scores all-conservative answers as +1 on both axes", () => {
    expect(computeAxis(allConservative(), "fiscal").score).toBe(1);
    expect(computeAxis(allConservative(), "social").score).toBe(1);
  });

  it("scores all-liberal answers as -1", () => {
    expect(computeAxis(allLiberal(), "fiscal").score).toBe(-1);
  });

  it("applies statement direction: agreeing with a liberal-leaning statement lowers the score", () => {
    const answers = answersFrom({ s03: 2 });
    expect(computeAxis(answers, "fiscal").score).toBe(-1);
  });

  it("treats Not sure as no data and Neutral as zero", () => {
    const sure = answersFrom({ s01: 2, s02: null });
    expect(computeAxis(sure, "fiscal")).toMatchObject({ score: 1, confidence: 1 / 9 });
    const neutral = answersFrom({ s01: 2, s02: 0 });
    expect(computeAxis(neutral, "fiscal").score).toBe(0.5);
  });

  it("returns null score and zero confidence with no answers", () => {
    expect(computeAxis(answersFrom({}), "social")).toEqual({
      score: null, confidence: 0, label: "Not enough answers",
    });
  });

  it("ignores statements without an axis", () => {
    const answers = answersFrom({ s20: 2, s21: 2, s22: 2 });
    expect(computeAxis(answers, "fiscal").score).toBeNull();
    expect(computeAxis(answers, "social").score).toBeNull();
  });

  it("computes confidence as answered axis items over total axis items", () => {
    const answers = answersFrom({ s10: 1, s11: 1, s12: 1 });
    expect(computeAxis(answers, "social").confidence).toBeCloseTo(3 / 10);
  });
});

describe("axis labels", () => {
  it.each([
    [null, "Not enough answers"],
    [0, "Mixed"],
    [0.19, "Mixed"],
    [-0.19, "Mixed"],
    [0.2, "Leans conservative"],
    [-0.2, "Leans liberal"],
    [0.59, "Leans conservative"],
    [0.6, "Strongly conservative"],
    [-0.6, "Strongly liberal"],
    [1, "Strongly conservative"],
  ])("labels %s as %s", (score, label) => {
    expect(axisLabel(score)).toBe(label);
  });
});

describe("topic summaries", () => {
  it("marks topics with every statement Not sure as unsure with no tier", () => {
    const topics = computeTopics(answersFrom({ s14: null, s15: null }, 1), { guns: 1 });
    const guns = topics.find((t) => t.topic_id === "guns")!;
    expect(guns).toMatchObject({ unsure: true, tier: null, stance: null, answered_count: 0, stance_label: null });
  });

  it("a partly answered topic is not unsure", () => {
    const topics = computeTopics(answersFrom({ s14: 2, s15: null }), { guns: 2 });
    expect(topics.find((t) => t.topic_id === "guns")).toMatchObject({
      unsure: false, tier: 2, stance: 2, answered_count: 1, stance_label: "agree",
    });
  });

  it.each<[Record<string, Stance | null>, string]>([
    [{ s14: 2, s15: -2 }, "mixed"],
    [{ s14: 2, s15: 1 }, "agree"],
    [{ s14: -2, s15: -1 }, "disagree"],
    [{ s14: 1, s15: 0 }, "mixed"],
    [{ s14: -1, s15: 0 }, "mixed"],
  ])("labels stance %j as %s", (map, label) => {
    const guns = computeTopics(answersFrom(map), {}).find((t) => t.topic_id === "guns")!;
    expect(guns.stance_label).toBe(label);
  });

  it("labels a three-statement topic just past the 0.5 boundary on both sides", () => {
    const negative = computeTopics(answersFrom({ s01: -1, s02: -1, s03: 0 }), {}).find((t) => t.topic_id === "taxes_spending")!;
    const positive = computeTopics(answersFrom({ s01: 1, s02: 1, s03: 0 }), {}).find((t) => t.topic_id === "taxes_spending")!;
    expect(negative.stance_label).toBe("disagree");
    expect(positive.stance_label).toBe("agree");
  });

  it("returns every topic in content order", () => {
    expect(computeTopics(answersFrom({}), {}).map((t) => t.topic_id)).toEqual(TOPICS.map((t) => t.id));
  });

  it("shows only topics with an answered statement", () => {
    expect(shownTopicIds(answersFrom({ s14: 1 }))).toEqual(["guns"]);
  });
});

describe("top issues", () => {
  it("stops after the first tier that reaches three topics", () => {
    const topics = [topic("guns", 1), topic("abortion", 2), topic("healthcare", 2), topic("education", 3)];
    expect(selectTopIssues(topics).ids).toEqual(["guns", "healthcare", "abortion"]);
  });

  it("takes whole tiers in order, ties in content order", () => {
    const topics = [topic("guns", 2), topic("taxes_spending", 1), topic("abortion", 2), topic("education", 3)];
    expect(selectTopIssues(topics).ids).toEqual(["taxes_spending", "abortion", "guns"]);
  });

  it("includes a whole tied tier but caps the list at five and flags the tie", () => {
    const ids = ["taxes_spending", "business_labor", "healthcare", "education", "abortion", "immigration", "guns"];
    const topics = ids.map((id) => topic(id, 1));
    const result = selectTopIssues(topics);
    expect(result.ids).toHaveLength(5);
    expect(result.tied).toBe(true);
    expect(result.selectedCount).toBe(7);
  });

  it("returns all topics when fewer than three exist", () => {
    const result = selectTopIssues([topic("guns", 1), topic("abortion", 2)]);
    expect(result.ids).toEqual(["guns", "abortion"]);
    expect(result.tied).toBe(false);
  });

  it("ignores unplaced topics", () => {
    expect(selectTopIssues([topic("guns", null)]).ids).toEqual([]);
  });

  it("does not flag a tie at exactly five", () => {
    const ids = ["taxes_spending", "business_labor", "healthcare", "education", "abortion"];
    expect(selectTopIssues(ids.map((id) => topic(id, 1))).tied).toBe(false);
  });
});

describe("profile hash and build", () => {
  const base = { answers: allConservative(), context: { first_time_colorado_voter: true }, tiers: { guns: 1 }, location: LOCATION };

  it("is stable for identical inputs and ignores updated_at and geocoded_at", () => {
    const a = buildProfile({ ...base, now: new Date("2026-01-01") });
    const b = buildProfile({ ...base, now: new Date("2026-06-01"), location: { ...LOCATION, geocoded_at: "2030-01-01T00:00:00Z" } });
    expect(a.profile_hash).toBe(b.profile_hash);
    expect(a.profile_hash).toMatch(/^[0-9a-f]{64}$/);
  });

  it("ignores answer order", () => {
    const reversed = [...base.answers].reverse();
    expect(buildProfile({ ...base, answers: reversed }).profile_hash).toBe(buildProfile(base).profile_hash);
  });

  it("changes when an answer changes", () => {
    const changed = base.answers.map((a) => (a.statement_id === "s01" ? { ...a, stance: -1 as const } : a));
    expect(buildProfile({ ...base, answers: changed }).profile_hash).not.toBe(buildProfile(base).profile_hash);
  });

  it("changes when a tier changes", () => {
    expect(buildProfile({ ...base, tiers: { guns: 2 } }).profile_hash).not.toBe(buildProfile(base).profile_hash);
  });

  it("changes when a district changes", () => {
    const moved = { ...LOCATION, districts: { ...LOCATION.districts, congressional: "1" } };
    expect(buildProfile({ ...base, location: moved }).profile_hash).not.toBe(buildProfile(base).profile_hash);
  });

  it("does not change when only context changes", () => {
    const other = buildProfile({ ...base, context: { first_time_colorado_voter: false } });
    expect(other.profile_hash).toBe(buildProfile(base).profile_hash);
  });

  it("fills missing answers with null and lists every statement", () => {
    const profile = buildProfile({ ...base, answers: [] });
    expect(profile.answers).toHaveLength(STATEMENTS.length);
    expect(profile.answers.every((a) => a.stance === null)).toBe(true);
  });

  it("builds a profile where every statement is Not sure with no axes, no tiers, all topics not sure", () => {
    const profile = buildProfile({ ...base, answers: answersFrom({}), tiers: {} });
    expect(profile.axes.fiscal.score).toBeNull();
    expect(profile.top_issues).toEqual([]);
    expect(profile.not_sure).toHaveLength(TOPICS.length);
    expect(profile.status).toBe("complete");
  });

  it("matches computeProfileHash for the same inputs", () => {
    const profile = buildProfile(base);
    expect(computeProfileHash(profile.answers, profile.topics, LOCATION)).toBe(profile.profile_hash);
  });
});
