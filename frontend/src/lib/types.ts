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

// ---------------------------------------------------------------- comparison (POST /compare)
// Mirrors backend/app/comparison/schemas.py and the research shapes it copies (RESEARCH_SPEC.md section 5).

export type Alignment = "matches" | "differs" | "mixed" | "unclear";
export type Lean = "left" | "lean_left" | "center" | "lean_right" | "right" | "unrated";
export type SourceKind = "official" | "nonpartisan_reference" | "campaign" | "news" | "advocacy" | "other";

export interface Citation {
  source_id: string;
  quote: string;
  verified: boolean;
}

export interface ResearchClaim {
  id: string;
  text: string;
  citations: Citation[];
  topic_ids?: string[];
}

export interface ResearchSource {
  id: string;
  url: string;
  title: string;
  outlet: string;
  domain: string;
  kind: SourceKind;
  lean: Lean;
  lean_provenance: string;
  lean_url: string | null;
  published_at: string | null;
  retrieved_at: string;
}

export interface ResearchGap {
  about: string;
  searched_for: string;
}

export interface ResearchConflict {
  about: string;
  claim_ids: string[];
}

export interface ResearchBalance {
  left: number;
  center: number;
  right: number;
  unrated: number;
  balanced: boolean;
  note: string | null;
}

export interface ComparisonIssue {
  topic_id: string;
  tier: number | null;
  statements: { statement_id: string; stance: Stance }[];
  contest_detail: string;
  alignment: Alignment;
  explanation: string;
  claim_ids: string[];
}

export interface ComparisonTally {
  total: number;
  compared: number;
  matches: number;
  differs: number;
  mixed: number;
  unclear: number;
  not_answered: number;
  not_in_research: number;
  uncategorized: number;
}

export interface ComparisonSubject {
  name: string;
  kind: "measure" | "candidate";
  candidate_id?: string;
  tally: ComparisonTally;
  issues: ComparisonIssue[];
  alignment_points: string[];
  difference_points: string[];
  not_answered: string[];
  not_in_research: string[];
  uncategorized: { label: string; claim_ids: string[] }[];
  narrative: string;
}

export interface ComparisonOk {
  status: "ok";
  contest_id: string;
  contest_type: "measure" | "candidate";
  profile_hash: string;
  research_built_at: string;
  subjects: ComparisonSubject[];
  claims: ResearchClaim[];
  sources: ResearchSource[];
  gaps: ResearchGap[];
  conflicts: ResearchConflict[];
  balance: ResearchBalance;
}

export interface ComparisonNeeds {
  status: "needs_research" | "needs_profile";
  contest_id: string;
}

export type ComparisonResult = ComparisonOk | ComparisonNeeds;

// Contest file records (BALLOTVIEW_SPEC.md section 5.1).
export interface ContestCandidate {
  id: string;
  name: string;
  party: string;
  running_mate: string | null;
}

export interface BallotTitleTable {
  caption: string;
  columns: string[];
  rows: string[][];
  note: string | null;
}

export interface Contest {
  id: string;
  type: "candidate" | "measure";
  level: "federal" | "state";
  title: string;
  number: string | null;
  ballot_title: string | null;
  ballot_title_table: BallotTitleTable | null;
  district: { kind: "congressional"; id: string } | null;
  candidates: ContestCandidate[];
  official_urls: string[];
}

export type ContestGroupId = "federal" | "state" | "measures";
