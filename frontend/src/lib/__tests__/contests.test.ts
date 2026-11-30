import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CONTESTS, GROUPS, congressionalDistrictFound, contestsFor, getContest, groupContests, groupOf } from "../contests";
import type { Contest } from "../types";

const FIXTURE = resolve(__dirname, "../../../../shared/fixtures/profile.sample.json");
const fixtureDistricts = JSON.parse(readFileSync(FIXTURE, "utf-8")).location.districts;

const ids = (contests: Contest[]) => contests.map((c) => c.id);
const STATEWIDE = ids(CONTESTS.filter((c) => c.district === null));
const DISTRICT = ids(CONTESTS.filter((c) => c.district !== null));

describe("CONTESTS", () => {
  it("is the contest file in ballot order", () => {
    expect(CONTESTS).toHaveLength(33);
    expect(CONTESTS[0].id).toBe("co-2026-us-senate");
    expect(CONTESTS.at(-1)!.id).toBe("co-2026-proposition-137");
  });
});

describe("getContest", () => {
  it("returns the record for a known ID", () => {
    expect(getContest("co-2026-amendment-87")?.title).toBe("Amendment 87: Graduated Income Tax");
  });

  it.each(["co-2026-nothing", "", "CO-2026-US-SENATE"])("returns null for unknown ID %j", (id) => {
    expect(getContest(id)).toBeNull();
  });
});

describe("contestsFor", () => {
  it("returns every statewide contest plus the district 7 contests for the shared fixture, in ballot order", () => {
    expect(fixtureDistricts.congressional).toBe("7");
    const ballot = contestsFor(fixtureDistricts);
    const expected = ids(CONTESTS.filter((c) => c.district === null || c.district.id === "7"));
    expect(ids(ballot)).toEqual(expected);
    expect(ids(ballot)).toContain("co-2026-us-house-7");
    expect(ids(ballot)).toEqual(expect.arrayContaining(["co-2026-cu-regent-7", "co-2026-state-board-of-education-7"]));
  });

  it.each([
    ["empty", { congressional: "" }],
    ["unknown", { congressional: "9" }],
    ["zero-padded", { congressional: "07" }],
    ["padded with spaces", { congressional: " 7" }],
    ["null", null],
    ["undefined", undefined],
  ])("returns the statewide contests only for a %s district", (_, districts) => {
    expect(ids(contestsFor(districts))).toEqual(STATEWIDE);
  });

  it.each(["1", "2", "3", "4", "5", "6", "7", "8"])("shows no other district's contests for district %s", (d) => {
    const ballot = contestsFor({ congressional: d });
    const districtIds = ballot.filter((c) => c.district !== null).map((c) => c.district!.id);
    expect(districtIds.every((id) => id === d)).toBe(true);
    expect(ids(ballot)).toContain(`co-2026-us-house-${d}`);
    expect(ballot.filter((c) => c.id.startsWith("co-2026-us-house-"))).toHaveLength(1);
  });

  it("gives every district contest to exactly one district", () => {
    const seen = ["1", "2", "3", "4", "5", "6", "7", "8"].flatMap((d) =>
      ids(contestsFor({ congressional: d })).filter((id) => DISTRICT.includes(id)),
    );
    expect(seen.sort()).toEqual([...DISTRICT].sort());
  });

  it("does not change the contest list", () => {
    const before = JSON.stringify(CONTESTS);
    contestsFor({ congressional: "3" }).pop();
    expect(JSON.stringify(CONTESTS)).toBe(before);
  });
});

describe("congressionalDistrictFound", () => {
  it.each([
    [{ congressional: "7" }, true],
    [{ congressional: "1" }, true],
    [{ congressional: "" }, false],
    [{ congressional: "9" }, false],
    [{ congressional: "07" }, false],
    [null, false],
  ])("%j -> %s", (districts, found) => {
    expect(congressionalDistrictFound(districts)).toBe(found);
  });
});

describe("groups", () => {
  it("uses the section 8.7 order and labels", () => {
    expect(GROUPS.map((g) => g.label)).toEqual(["Federal", "State", "Measures"]);
  });

  it("puts offices by level and every measure in Measures", () => {
    expect(groupOf(getContest("co-2026-us-house-7")!)).toBe("federal");
    expect(groupOf(getContest("co-2026-cu-regent-7")!)).toBe("state");
    expect(groupOf(getContest("co-2026-governor")!)).toBe("state");
    expect(groupOf(getContest("co-2026-proposition-nn")!)).toBe("measures");
  });

  it("keeps ballot order within each group and covers every contest once", () => {
    const ballot = contestsFor(fixtureDistricts);
    const groups = groupContests(ballot);
    expect(groups.map((g) => g.id)).toEqual(["federal", "state", "measures"]);
    expect(groups.flatMap((g) => ids(g.contests)).sort()).toEqual(ids(ballot).sort());
    for (const g of groups) {
      const positions = g.contests.map((c) => CONTESTS.indexOf(c));
      expect(positions).toEqual([...positions].sort((a, b) => a - b));
    }
    expect(ids(groups[0].contests)).toEqual(["co-2026-us-senate", "co-2026-us-house-7"]);
    expect(groups[2].contests).toHaveLength(14);
  });

  it("hides a group with no items", () => {
    const measuresOnly = CONTESTS.filter((c) => c.type === "measure");
    expect(groupContests(measuresOnly).map((g) => g.id)).toEqual(["measures"]);
    expect(groupContests([])).toEqual([]);
  });
});
