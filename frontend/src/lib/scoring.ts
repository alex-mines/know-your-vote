import { CONTEXT_ITEMS, STATEMENTS, TOPICS, statementsForTopic } from "./content";
import { canonicalJson, sha256Hex } from "./hash";
import type {
  Answer,
  AxisId,
  Profile,
  ProfileAxis,
  ProfileContext,
  ProfileLocation,
  ProfileTopic,
  Stance,
} from "./types";

export const LABEL_MIXED_BELOW = 0.2;
export const LABEL_STRONG_FROM = 0.6;
export const TOP_ISSUES_MIN = 3;
export const TOP_ISSUES_MAX = 5;

export function stanceOf(answers: Answer[], statementId: string): Stance | null {
  return answers.find((a) => a.statement_id === statementId)?.stance ?? null;
}

export function normalizeAnswers(answers: Answer[]): Answer[] {
  return STATEMENTS.map((s) => ({ statement_id: s.id, stance: stanceOf(answers, s.id) }));
}

function mean(values: number[]): number {
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}

export function computeTopics(answers: Answer[], tiers: Record<string, number>): ProfileTopic[] {
  return TOPICS.map((topic) => {
    const values = statementsForTopic(topic.id)
      .map((s) => stanceOf(answers, s.id))
      .filter((v): v is Stance => v !== null);
    if (values.length === 0) {
      return { topic_id: topic.id, answered_count: 0, stance: null, stance_label: null, unsure: true, tier: null };
    }
    const average = mean(values);
    return {
      topic_id: topic.id,
      answered_count: values.length,
      stance: average,
      stance_label: average < -0.5 ? "disagree" : average > 0.5 ? "agree" : "mixed",
      unsure: false,
      tier: tiers[topic.id] ?? null,
    };
  });
}

export function axisLabel(score: number | null): string {
  if (score === null) return "Not enough answers";
  const size = Math.abs(score);
  if (size < LABEL_MIXED_BELOW) return "Mixed";
  const side = score < 0 ? "liberal" : "conservative";
  return size >= LABEL_STRONG_FROM ? `Strongly ${side}` : `Leans ${side}`;
}

export function axisItems(axis: AxisId) {
  const topicIds = new Set(TOPICS.filter((t) => t.axis === axis).map((t) => t.id));
  return STATEMENTS.filter((s) => topicIds.has(s.topic_id) && s.direction !== 0);
}

export function signedValue(stance: Stance, direction: number): number {
  const value = (stance / 2) * direction;
  return value === 0 ? 0 : value;
}

export function computeAxis(answers: Answer[], axis: AxisId): ProfileAxis {
  const items = axisItems(axis);
  const signed = items.flatMap((s) => {
    const stance = stanceOf(answers, s.id);
    return stance === null ? [] : [signedValue(stance, s.direction)];
  });
  if (signed.length === 0) return { score: null, confidence: 0, label: axisLabel(null) };
  const score = mean(signed);
  return { score, confidence: signed.length / items.length, label: axisLabel(score) };
}

export interface TopIssues {
  ids: string[];
  selectedCount: number;
  tied: boolean;
}

export function selectTopIssues(topics: ProfileTopic[]): TopIssues {
  const order = new Map(TOPICS.map((t, i) => [t.id, i]));
  const tiers = [...new Set(topics.flatMap((t) => (t.tier === null ? [] : [t.tier])))].sort((a, b) => a - b);
  const selected: string[] = [];
  for (const tier of tiers) {
    const inTier = topics
      .filter((t) => t.tier === tier)
      .map((t) => t.topic_id)
      .sort((a, b) => order.get(a)! - order.get(b)!);
    selected.push(...inTier);
    if (selected.length >= TOP_ISSUES_MIN) break;
  }
  return { ids: selected.slice(0, TOP_ISSUES_MAX), selectedCount: selected.length, tied: selected.length > TOP_ISSUES_MAX };
}

export function shownTopicIds(answers: Answer[]): string[] {
  return computeTopics(answers, {}).filter((t) => !t.unsure).map((t) => t.topic_id);
}

export function computeProfileHash(answers: Answer[], topics: ProfileTopic[], location: ProfileLocation): string {
  const tiers: Record<string, number | null> = {};
  for (const t of topics) tiers[t.topic_id] = t.tier;
  return sha256Hex(
    canonicalJson({
      answers: normalizeAnswers(answers),
      tiers,
      location: {
        state: location.state,
        county_fips: location.county_fips,
        districts: location.districts,
      },
    }),
  );
}

export function importanceUnsureIds(topics: ProfileTopic[]): string[] {
  return topics.filter((t) => !t.unsure && t.tier === null).map((t) => t.topic_id);
}

export interface ProfileInput {
  answers: Answer[];
  context: ProfileContext;
  tiers: Record<string, number>;
  location: ProfileLocation;
  now?: Date;
}

export function emptyContext(): ProfileContext {
  return Object.fromEntries(CONTEXT_ITEMS.map((c) => [c.field, null])) as unknown as ProfileContext;
}

export function buildProfile(input: ProfileInput): Profile {
  const answers = normalizeAnswers(input.answers);
  const topics = computeTopics(answers, input.tiers);
  return {
    schema_version: 1,
    status: "complete",
    profile_hash: computeProfileHash(answers, topics, input.location),
    updated_at: (input.now ?? new Date()).toISOString(),
    location: input.location,
    answers,
    context: { ...emptyContext(), ...input.context },
    topics,
    axes: { fiscal: computeAxis(answers, "fiscal"), social: computeAxis(answers, "social") },
    top_issues: selectTopIssues(topics).ids,
    not_sure: topics.filter((t) => t.unsure).map((t) => t.topic_id),
    importance_unsure: importanceUnsureIds(topics),
  };
}
