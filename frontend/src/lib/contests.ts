import raw from "@/content/co-2026.json";
import type { Contest, ContestGroupId, Districts } from "./types";

// The contest file, in ballot order (BALLOTVIEW_SPEC.md section 6). shared/contests/co-2026.json is the
// source; scripts/sync-contests.mjs copies it into src/content/ because Next.js does not resolve files
// outside frontend/. Tests import the shared file directly (vitest.config.mts).
export const CONTESTS = raw.contests as Contest[];

const BY_ID = new Map(CONTESTS.map((c) => [c.id, c]));

/** null for an unknown ID; callers must not crash (section 6, contract 1). */
export function getContest(id: string): Contest | null {
  return BY_ID.get(id) ?? null;
}

/**
 * The user's ballot, in ballot order (section 8.1): every statewide contest plus the district contests
 * whose district matches. Exact string match, no trimming or number parsing. Pure.
 */
export function contestsFor(districts: Pick<Districts, "congressional"> | null | undefined): Contest[] {
  const congressional = districts?.congressional;
  return CONTESTS.filter(
    (c) => c.district === null || (c.district.kind === "congressional" && c.district.id === congressional),
  );
}

/** False when the congressional district is empty or matches no contest (section 12: show the address message). */
export function congressionalDistrictFound(districts: Pick<Districts, "congressional"> | null | undefined): boolean {
  const congressional = districts?.congressional;
  return !!congressional && CONTESTS.some((c) => c.district?.kind === "congressional" && c.district.id === congressional);
}

export const GROUPS: { id: ContestGroupId; label: string }[] = [
  { id: "federal", label: "Federal" },
  { id: "state", label: "State" },
  { id: "measures", label: "Measures" },
];

export function groupOf(contest: Contest): ContestGroupId {
  if (contest.type === "measure") return "measures";
  return contest.level === "federal" ? "federal" : "state";
}

/** Groups in section 8.7 order, ballot order within each, empty groups left out. */
export function groupContests(contests: Contest[]): { id: ContestGroupId; label: string; contests: Contest[] }[] {
  return GROUPS.map((g) => ({ ...g, contests: contests.filter((c) => groupOf(c) === g.id) })).filter(
    (g) => g.contests.length > 0,
  );
}
