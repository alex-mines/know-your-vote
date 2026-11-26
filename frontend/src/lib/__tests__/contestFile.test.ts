import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// Validation test for shared/contests/co-2026.json (BALLOTVIEW_SPEC.md section 14, item 1).
// KYV_CONTESTS_PATH overrides the path, as in backend/app/research/contests.py.
const PATH = process.env.KYV_CONTESTS_PATH || resolve(__dirname, "../../../../shared/contests/co-2026.json");

type Candidate = { id: string; name: string; party: string; running_mate: string | null };
type Contest = {
  id: string;
  type: "candidate" | "measure";
  level: "federal" | "state";
  title: string;
  number: string | null;
  ballot_title: string | null;
  ballot_title_table: { caption: string; columns: string[]; rows: string[][]; note: string | null } | null;
  district: { kind: string; id: string } | null;
  candidates: Candidate[];
  official_urls: string[];
};

const file = JSON.parse(readFileSync(PATH, "utf-8"));
const contests: Contest[] = file.contests;
const CONTEST_ID = /^co-2026-[a-z0-9]+(?:-[a-z0-9]+)*$/;

/** Same rule as slugify in backend/app/research/contests.py: "José O'Neil Jr." -> "jose-o-neil-jr". */
function slugify(name: string): string {
  const ascii = name.normalize("NFKD").replace(/[^\x00-\x7f]/g, "");
  return ascii.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

const byPrefix = (prefix: string) => contests.filter((c) => c.id.startsWith(prefix));
const districtIds = (prefix: string) => byPrefix(prefix).map((c) => c.district?.id);

describe("contest file wrapper", () => {
  it("has schema version 1 and the 2026 general election", () => {
    expect(file.schema_version).toBe(1);
    expect(file.election).toEqual({ date: "2026-11-03", name: "2026 Colorado General Election" });
  });

  it("gives every source a URL and a retrieved_at date", () => {
    expect(file.sources.length).toBeGreaterThan(0);
    for (const source of file.sources) {
      expect(source.name).toBeTruthy();
      expect(source.url).toMatch(/^https:\/\//);
      expect(source.retrieved_at).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    }
  });
});

describe("contest IDs", () => {
  it("are unique and match the contests.py pattern", () => {
    const ids = contests.map((c) => c.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const id of ids) expect(id).toMatch(CONTEST_ID);
  });

  it("give every candidate <contest id>--<name slug>, unique within the contest", () => {
    for (const contest of contests) {
      const ids = contest.candidates.map((p) => p.id);
      expect(ids).toEqual(contest.candidates.map((p) => `${contest.id}--${slugify(p.name)}`));
      expect(new Set(ids).size).toBe(ids.length);
    }
  });

  it("slugify matches the backend rule", () => {
    expect(slugify("José O'Neil Jr.")).toBe("jose-o-neil-jr");
    expect(slugify("Lisa Escárcega")).toBe("lisa-escarcega");
    expect(slugify('Mark "Marky Jr" Elworth')).toBe("mark-marky-jr-elworth");
  });
});

describe("contest set", () => {
  it("has exactly 14 measures", () => {
    expect(contests.filter((c) => c.type === "measure")).toHaveLength(14);
  });

  it("has exactly 8 US House contests, districts 1 to 8", () => {
    expect(districtIds("co-2026-us-house-")).toEqual(["1", "2", "3", "4", "5", "6", "7", "8"]);
  });

  it("locks the Regent and Board of Education seats to the SOS list", () => {
    expect(districtIds("co-2026-cu-regent-")).toEqual(["2", "6", "7"]);
    expect(districtIds("co-2026-state-board-of-education-")).toEqual(["1", "3", "7"]);
  });

  it("has the statewide offices", () => {
    for (const id of ["us-senate", "governor", "secretary-of-state", "treasurer", "attorney-general"]) {
      expect(contests.find((c) => c.id === `co-2026-${id}`)?.district).toBeNull();
    }
  });
});

describe("contest records", () => {
  it("use only the allowed type and level values and have official URLs", () => {
    for (const c of contests) {
      expect(["candidate", "measure"]).toContain(c.type);
      expect(["federal", "state"]).toContain(c.level);
      expect(c.title).toBeTruthy();
      expect(c.official_urls.length).toBeGreaterThan(0);
    }
  });

  it("use a bare congressional district number", () => {
    for (const c of contests.filter((c) => c.district !== null)) {
      expect(c.district).toEqual({ kind: "congressional", id: expect.stringMatching(/^[1-8]$/) });
    }
  });

  it("give candidate contests candidates and no measure fields", () => {
    for (const c of contests.filter((c) => c.type === "candidate")) {
      expect(c.candidates.length).toBeGreaterThan(0);
      expect(c.ballot_title).toBeNull();
      expect(c.ballot_title_table).toBeNull();
      expect(c.number).toBeNull();
      for (const p of c.candidates) expect(p.party).toBeTruthy();
    }
  });

  it("give measures a number, a ballot title and no candidates", () => {
    for (const c of contests.filter((c) => c.type === "measure")) {
      expect(c.candidates).toEqual([]);
      expect(c.district).toBeNull();
      expect(c.ballot_title).toBeTruthy();
      expect(c.number).toMatch(/^([0-9]+|[A-Z]+)$/);
      const kind = c.id.startsWith("co-2026-amendment-") ? "Amendment" : "Proposition";
      expect(c.id).toBe(`co-2026-${kind.toLowerCase()}-${c.number!.toLowerCase()}`);
      expect(c.title.startsWith(`${kind} ${c.number}: `)).toBe(true);
    }
  });

  it("set running_mate on the Governor ticket only", () => {
    for (const c of contests) {
      for (const p of c.candidates) {
        if (c.id === "co-2026-governor") expect(p.running_mate).toBeTruthy();
        else expect(p.running_mate).toBeNull();
      }
    }
  });

  it("set ballot_title_table on Amendment 87 only, with full rows", () => {
    const withTable = contests.filter((c) => c.ballot_title_table !== null);
    expect(withTable.map((c) => c.id)).toEqual(["co-2026-amendment-87"]);
    const table = withTable[0].ballot_title_table!;
    expect(table.caption).toBeTruthy();
    expect(table.rows.length).toBeGreaterThan(0);
    for (const row of table.rows) expect(row).toHaveLength(table.columns.length);
  });
});
