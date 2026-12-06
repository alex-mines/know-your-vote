import { describe, expect, it } from "vitest";
import { CONTEXT_ITEMS, STATEMENTS } from "../content";
import {
  TOTAL_ITEMS, answerContext, answerStatement, answeredCount, continueFromTimeline, currentItem,
  editAnswers, goBack, newDraft, setLocation, setTiers,
} from "../surveyFlow";
import type { SurveyDraft } from "../types";
import { LOCATION } from "./helpers";

function answerAll(draft: SurveyDraft, stance: -2 | -1 | 0 | 1 | 2 | null): SurveyDraft {
  let current = draft;
  for (const s of STATEMENTS) current = answerStatement(current, s.id, stance);
  for (const c of CONTEXT_ITEMS) current = answerContext(current, c.field, true);
  return current;
}

const started = () => setLocation(newDraft(), LOCATION);

describe("survey flow", () => {
  it("starts at location with no answers", () => {
    expect(newDraft()).toMatchObject({ step: "location", index: 0, location: null, answers: [] });
  });

  it("moves to the first statement once the location is set", () => {
    expect(started()).toMatchObject({ step: "statements", index: 0, location: LOCATION });
  });

  it("records a stance and advances", () => {
    const next = answerStatement(started(), "s01", 2);
    expect(next.index).toBe(1);
    expect(next.answers).toEqual([{ statement_id: "s01", stance: 2 }]);
  });

  it("keeps Neutral (0) and Not sure (null) distinct", () => {
    let draft = answerStatement(started(), "s01", 0);
    draft = answerStatement(draft, "s02", null);
    expect(draft.answers).toEqual([
      { statement_id: "s01", stance: 0 },
      { statement_id: "s02", stance: null },
    ]);
  });

  it("replaces an earlier answer after going back", () => {
    let draft = answerStatement(started(), "s01", 2);
    draft = goBack(draft);
    expect(draft.index).toBe(0);
    draft = answerStatement(draft, "s01", -1);
    expect(draft.answers).toEqual([{ statement_id: "s01", stance: -1 }]);
    expect(draft.index).toBe(1);
  });

  it("goes back from the first statement to location", () => {
    expect(goBack(started())).toMatchObject({ step: "location" });
  });

  it("shows context items after all statements", () => {
    expect(currentItem({ ...started(), index: STATEMENTS.length })).toMatchObject({ kind: "context" });
    expect(currentItem({ ...started(), index: STATEMENTS.length - 1 })).toMatchObject({ kind: "statement" });
    expect(TOTAL_ITEMS).toBe(STATEMENTS.length + CONTEXT_ITEMS.length);
  });

  it("goes to the timeline after the last item", () => {
    const draft = answerAll(started(), 1);
    expect(draft.step).toBe("timeline");
    expect(draft.context.first_time_colorado_voter).toBe(true);
  });

  it("skips the timeline when every statement is Not sure", () => {
    expect(answerAll(started(), null).step).toBe("summary");
  });

  it("goes back from the timeline to the last item", () => {
    const back = goBack(answerAll(started(), 1));
    expect(back).toMatchObject({ step: "statements", index: TOTAL_ITEMS - 1 });
  });

  it("goes back from the summary to the timeline, or to the last item when there is no timeline", () => {
    const withTimeline = continueFromTimeline(answerAll(started(), 1));
    expect(goBack(withTimeline).step).toBe("timeline");
    const noTimeline = answerAll(started(), null);
    expect(goBack(noTimeline)).toMatchObject({ step: "statements", index: TOTAL_ITEMS - 1 });
  });

  it("stores tiers and continues to summary", () => {
    let draft = setTiers(answerAll(started(), 1), { guns: 1 });
    draft = continueFromTimeline(draft);
    expect(draft).toMatchObject({ step: "summary", tiers: { guns: 1 } });
  });

  it("edit my answers returns to the first statement and keeps answers", () => {
    const draft = editAnswers(continueFromTimeline(answerAll(started(), 1)));
    expect(draft).toMatchObject({ step: "statements", index: 0 });
    expect(draft.answers).toHaveLength(STATEMENTS.length);
  });

  it("never stores a raw address on the draft", () => {
    const draft = answerAll(started(), 1);
    expect(JSON.stringify(draft)).not.toMatch(/address/i);
  });
});

describe("answeredCount", () => {
  it("counts saved answers, including Not sure and yes/no items, and does not drop after Back", () => {
    let draft = setLocation(newDraft(), LOCATION);
    expect(answeredCount(draft)).toBe(0);
    draft = answerStatement(draft, STATEMENTS[0].id, 1);
    draft = answerStatement(draft, STATEMENTS[1].id, null);
    draft = answerStatement(draft, STATEMENTS[2].id, 0);
    expect(answeredCount(draft)).toBe(3);
    draft = goBack(goBack(draft));
    expect(answeredCount(draft)).toBe(3);
    draft = answerStatement(draft, STATEMENTS[1].id, 2);
    expect(answeredCount(draft)).toBe(3);
  });

  it("reaches the total when every item is answered", () => {
    let draft = answerAll(setLocation(newDraft(), LOCATION), 1);
    for (const c of CONTEXT_ITEMS) draft = answerContext(draft, c.field, false);
    expect(answeredCount(draft)).toBe(TOTAL_ITEMS);
  });
});
