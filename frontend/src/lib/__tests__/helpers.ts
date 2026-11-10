import { STATEMENTS } from "../content";
import type { Answer, ProfileLocation, Stance } from "../types";

export const LOCATION: ProfileLocation = {
  state: "CO",
  county_fips: "08059",
  county_name: "Jefferson",
  districts: { congressional: "7", state_senate: "20", state_house: "23" },
  geocoded_at: "2026-11-10T00:00:00.000Z",
};

export function answersFrom(map: Record<string, Stance | null>, fill: Stance | null = null): Answer[] {
  return STATEMENTS.map((s) => ({ statement_id: s.id, stance: s.id in map ? map[s.id] : fill }));
}

export function allConservative(): Answer[] {
  return STATEMENTS.map((s) => ({
    statement_id: s.id,
    stance: (s.direction === 0 ? 0 : s.direction === 1 ? 2 : -2) as Stance,
  }));
}

export function allLiberal(): Answer[] {
  return STATEMENTS.map((s) => ({
    statement_id: s.id,
    stance: (s.direction === 0 ? 0 : s.direction === 1 ? -2 : 2) as Stance,
  }));
}
