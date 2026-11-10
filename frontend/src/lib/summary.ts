import { TOPICS, statementsForTopic, topicById } from "./content";
import { computeAxis, selectTopIssues, signedValue, stanceOf, computeTopics } from "./scoring";
import type { Answer, AxisId, ProfileTopic, Stance } from "./types";

export interface SummaryView {
  fiscal: string;
  social: string;
  topIssues: string[];
  topIssuesTied: boolean;
  tiedGroups: string[][];
  notSure: string[];
}

function topicSignedMean(answers: Answer[], topicId: string): number | null {
  const values = statementsForTopic(topicId).flatMap((s) => {
    const stance = stanceOf(answers, s.id);
    return stance === null || s.direction === 0 ? [] : [signedValue(stance as Stance, s.direction)];
  });
  return values.length === 0 ? null : values.reduce((a, b) => a + b, 0) / values.length;
}

function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export function axisSentence(answers: Answer[], axis: AxisId): string {
  const result = computeAxis(answers, axis);
  if (result.score === null) return `There were not enough answers to describe your ${axis} views.`;
  const perTopic = TOPICS.filter((t) => t.axis === axis).flatMap((t) => {
    const value = topicSignedMean(answers, t.id);
    return value === null ? [] : [{ name: t.name.toLowerCase(), value }];
  });
  if (result.label === "Mixed") {
    return `Your ${axis} answers were mixed. They pointed in different directions across ${joinNames(perTopic.map((p) => p.name))}.`;
  }
  const side = result.score < 0 ? "liberal" : "conservative";
  const lead = result.label.startsWith("Strongly") ? `You lean strongly ${side}` : `You lean ${side}`;
  const sign = Math.sign(result.score);
  const drivers = perTopic
    .filter((p) => Math.sign(p.value) === sign)
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
    .slice(0, 3)
    .map((p) => p.name);
  return `${lead} on ${axis} issues. Your answers pointed that way on ${joinNames(drivers)}.`;
}

export function buildSummary(answers: Answer[], topics: ProfileTopic[]): SummaryView {
  const top = selectTopIssues(topics);
  const tiers = [...new Set(topics.flatMap((t) => (t.tier === null ? [] : [t.tier])))].sort((a, b) => a - b);
  const order = new Map(TOPICS.map((t, i) => [t.id, i]));
  const groups: string[][] = [];
  const shown = new Set(top.ids);
  for (const tier of tiers) {
    const ids = topics
      .filter((t) => t.tier === tier && shown.has(t.topic_id))
      .map((t) => t.topic_id)
      .sort((a, b) => order.get(a)! - order.get(b)!);
    if (ids.length) groups.push(ids);
  }
  return {
    fiscal: axisSentence(answers, "fiscal"),
    social: axisSentence(answers, "social"),
    topIssues: top.ids,
    topIssuesTied: top.tied,
    tiedGroups: groups,
    notSure: topics.filter((t) => t.unsure).map((t) => t.topic_id),
  };
}

export function summaryFromInputs(answers: Answer[], tiers: Record<string, number>): SummaryView {
  return buildSummary(answers, computeTopics(answers, tiers));
}

export function topicName(id: string): string {
  return topicById(id).name;
}
