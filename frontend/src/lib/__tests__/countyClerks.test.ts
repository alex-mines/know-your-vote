import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// Validation test for shared/contests/co-county-clerks.json (BALLOTVIEW_SPEC.md sections 5.2 and 14, item 2).
// KYV_COUNTY_CLERKS_PATH overrides the path, so a broken copy can be checked without editing the real file.
const PATH =
  process.env.KYV_COUNTY_CLERKS_PATH || resolve(__dirname, "../../../../shared/contests/co-county-clerks.json");
const FIXTURE = resolve(__dirname, "../../../../shared/fixtures/profile.sample.json");

type County = { name: string; clerk_url: string; sample_ballot_url: string | null };

const table: Record<string, County> = JSON.parse(readFileSync(PATH, "utf-8"));
const entries = Object.entries(table);

const isHttpsUrl = (value: unknown) => typeof value === "string" && URL.canParse(value) && value.startsWith("https://");

/** The keys of the entries that fail the check, so a failure names the county. */
const failing = (ok: (county: County) => boolean) => entries.filter(([, c]) => !ok(c)).map(([fips]) => fips);

describe("county clerk table", () => {
  it("has all 64 counties", () => {
    expect(entries).toHaveLength(64);
  });

  it("is keyed by 5-digit Colorado FIPS codes", () => {
    expect(entries.map(([fips]) => fips).filter((fips) => !/^08\d{3}$/.test(fips))).toEqual([]);
  });

  it("gives every entry exactly the three fields", () => {
    expect(failing((c) => Object.keys(c).sort().join() === "clerk_url,name,sample_ballot_url")).toEqual([]);
  });

  it("gives every county a unique name without the word County", () => {
    // The page writes "{name} County's sample ballot" (section 8.8).
    expect(failing((c) => Boolean(c.name) && c.name === c.name.trim() && !/\bcounty\b/i.test(c.name))).toEqual([]);
    expect(new Set(entries.map(([, c]) => c.name)).size).toBe(entries.length);
  });

  it("gives every entry an https clerk URL", () => {
    expect(failing((c) => isHttpsUrl(c.clerk_url))).toEqual([]);
  });

  it("has a sample ballot URL that is https or null", () => {
    expect(failing((c) => c.sample_ballot_url === null || isHttpsUrl(c.sample_ballot_url))).toEqual([]);
  });

  it("finds the shared fixture's county by its FIPS code", () => {
    const { location } = JSON.parse(readFileSync(FIXTURE, "utf-8"));
    expect(table[location.county_fips]?.name).toBe(location.county_name);
  });
});
