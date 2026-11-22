import raw from "@/content/survey-content.json";
import type { ContextItem, Statement, Topic } from "./types";

export const TOPICS = raw.topics as Topic[];
export const STATEMENTS = raw.statements as Statement[];
export const CONTEXT_ITEMS = raw.context_items as ContextItem[];

export const SUMMARY_DISCLAIMER = "This summary describes your answers. It is not a voting recommendation.";

export function topicById(id: string): Topic {
  const topic = TOPICS.find((t) => t.id === id);
  if (!topic) throw new Error(`Unknown topic ${id}`);
  return topic;
}

export function statementsForTopic(topicId: string): Statement[] {
  return STATEMENTS.filter((s) => s.topic_id === topicId);
}
