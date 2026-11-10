import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { STATEMENTS } from "../content";
import { buildProfile } from "../scoring";
import type { Stance } from "../types";
import { LOCATION } from "./helpers";

const FIXTURE = resolve(__dirname, "../../../../shared/fixtures/profile.sample.json");
const BACKEND_CONTENT = resolve(__dirname, "../../content/survey-content.json");

function sample() {
  const stances: Stance[] = [2, 1, -2, 1, -1, 2, 0, -1, 1, -2, 0, 1, 2, 0, -1, 2, -1, 1, 0, 1, -2, 2];
  const answers = STATEMENTS.map((s, i) => ({ statement_id: s.id, stance: (s.id === "s14" ? null : stances[i]) as Stance | null }));
  answers[14].stance = null;
  return buildProfile({
    answers,
    context: { first_time_colorado_voter: false },
    tiers: { taxes_spending: 1, abortion: 1, water_lands: 2, education: 3, immigration: 3, healthcare: 4 },
    location: LOCATION,
    now: new Date("2026-11-10T12:00:00.000Z"),
  });
}

describe("shared profile fixture", () => {
  it("matches what buildProfile produces so the Pydantic mirror validates real output", () => {
    if (process.env.FIXTURE_UPDATE) writeFileSync(FIXTURE, `${JSON.stringify(sample(), null, 2)}\n`);
    expect(JSON.parse(readFileSync(FIXTURE, "utf8"))).toEqual(sample());
  });

  it("shows the sample covers a Not sure topic", () => {
    expect(sample().not_sure).toContain("guns");
  });

  it("survey content file is the single source the backend reads", () => {
    expect(JSON.parse(readFileSync(BACKEND_CONTENT, "utf8")).statements).toHaveLength(STATEMENTS.length);
  });
});
