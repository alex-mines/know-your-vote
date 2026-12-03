import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ALLSIDES_ATTRIBUTION, ALLSIDES_LICENSE_URL, ALLSIDES_RATINGS_URL, LEAN_LABELS } from "../leanAttribution";

const LEAN_FILE = resolve(__dirname, "../../../../backend/data/source_lean.json");

describe("AllSides attribution", () => {
  it("matches the backend lean file", () => {
    const lean = JSON.parse(readFileSync(LEAN_FILE, "utf8"));
    expect(ALLSIDES_ATTRIBUTION).toBe(lean.attribution);
    expect(ALLSIDES_RATINGS_URL).toBe(lean.attribution_url);
    expect(lean.attribution).toContain(ALLSIDES_LICENSE_URL);
  });

  it("shows unrated as Not rated, never as center", () => {
    expect(LEAN_LABELS.unrated).toBe("Not rated");
  });
});
