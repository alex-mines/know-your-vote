import { CONTEXT_ITEMS, STATEMENTS } from "./content";
import { shownTopicIds } from "./scoring";
import type { Answer, ProfileContext, ProfileLocation, Stance, SurveyDraft } from "./types";

export const TOTAL_ITEMS = STATEMENTS.length + CONTEXT_ITEMS.length;

export function newDraft(location: ProfileLocation | null = null): SurveyDraft {
  return {
    schema_version: 1,
    step: "location",
    index: 0,
    location,
    answers: [],
    context: Object.fromEntries(CONTEXT_ITEMS.map((c) => [c.field, null])) as unknown as ProfileContext,
    tiers: {},
  };
}

export function answeredCount(draft: SurveyDraft): number {
  const context = CONTEXT_ITEMS.filter((c) => draft.context[c.field] !== null).length;
  return draft.answers.length + context;
}

export function setLocation(draft: SurveyDraft, location: ProfileLocation): SurveyDraft {
  return { ...draft, location, step: "statements", index: 0 };
}

function afterLastItem(draft: SurveyDraft): SurveyDraft {
  const hasTimeline = shownTopicIds(draft.answers).length > 0;
  return { ...draft, step: hasTimeline ? "timeline" : "summary", index: TOTAL_ITEMS };
}

function advance(draft: SurveyDraft): SurveyDraft {
  const next = draft.index + 1;
  return next >= TOTAL_ITEMS ? afterLastItem(draft) : { ...draft, index: next };
}

export function answerStatement(draft: SurveyDraft, statementId: string, stance: Stance | null): SurveyDraft {
  const answers: Answer[] = [
    ...draft.answers.filter((a) => a.statement_id !== statementId),
    { statement_id: statementId, stance },
  ];
  return advance({ ...draft, answers });
}

export function answerContext(draft: SurveyDraft, field: keyof ProfileContext, value: boolean): SurveyDraft {
  return advance({ ...draft, context: { ...draft.context, [field]: value } });
}

export function goBack(draft: SurveyDraft): SurveyDraft {
  if (draft.step === "location") return draft;
  if (draft.step === "statements") {
    return draft.index <= 0 ? { ...draft, step: "location", index: 0 } : { ...draft, index: draft.index - 1 };
  }
  const hasTimeline = shownTopicIds(draft.answers).length > 0;
  if (draft.step === "summary" && hasTimeline) return { ...draft, step: "timeline" };
  return { ...draft, step: "statements", index: TOTAL_ITEMS - 1 };
}

export function setTiers(draft: SurveyDraft, tiers: Record<string, number>): SurveyDraft {
  return { ...draft, tiers };
}

export function continueFromTimeline(draft: SurveyDraft): SurveyDraft {
  return { ...draft, step: "summary" };
}

export function editAnswers(draft: SurveyDraft): SurveyDraft {
  return { ...draft, step: "statements", index: 0 };
}

export function currentItem(draft: SurveyDraft):
  | { kind: "statement"; statement: (typeof STATEMENTS)[number] }
  | { kind: "context"; item: (typeof CONTEXT_ITEMS)[number] }
  | null {
  if (draft.index < STATEMENTS.length) return { kind: "statement", statement: STATEMENTS[draft.index] };
  const item = CONTEXT_ITEMS[draft.index - STATEMENTS.length];
  return item ? { kind: "context", item } : null;
}
