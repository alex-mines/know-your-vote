export type Stance = -2 | -1 | 0 | 1 | 2;
export type AxisId = "fiscal" | "social";

export interface Topic {
  id: string;
  name: string;
  axis: AxisId | null;
}

export interface Statement {
  id: string;
  topic_id: string;
  direction: -1 | 0 | 1;
  text: string;
  plain_text: string;
  meaning_note: string;
}

export interface ContextItem {
  id: string;
  field: keyof ProfileContext;
  text: string;
}

export interface Districts {
  congressional: string;
  state_senate: string;
  state_house: string;
}

export interface ProfileLocation {
  state: "CO";
  county_fips: string;
  county_name: string;
  districts: Districts;
  geocoded_at: string;
}

export interface Answer {
  statement_id: string;
  stance: Stance | null;
}

export interface ProfileContext {
  first_time_colorado_voter: boolean | null;
}

export interface ProfileTopic {
  topic_id: string;
  answered_count: number;
  stance: number | null;
  stance_label: "disagree" | "mixed" | "agree" | null;
  unsure: boolean;
  tier: number | null;
}

export interface ProfileAxis {
  score: number | null;
  confidence: number;
  label: string;
}

export interface Profile {
  schema_version: 1;
  status: "complete";
  profile_hash: string;
  updated_at: string;
  location: ProfileLocation;
  answers: Answer[];
  context: ProfileContext;
  topics: ProfileTopic[];
  axes: { fiscal: ProfileAxis; social: ProfileAxis };
  top_issues: string[];
  not_sure: string[];
  importance_unsure: string[];
}

export type SurveyStep = "location" | "statements" | "timeline" | "summary";

export interface SurveyDraft {
  schema_version: 1;
  step: SurveyStep;
  index: number;
  location: ProfileLocation | null;
  answers: Answer[];
  context: ProfileContext;
  tiers: Record<string, number>;
}

export type ProfileStatus = "none" | "complete" | "outdated";
