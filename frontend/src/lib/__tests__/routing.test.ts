import { describe, expect, it } from "vitest";
import { resolveRoute } from "../routing";

describe("route guard", () => {
  it("shows the survey at root and welcome when there is no profile", () => {
    expect(resolveRoute("/", "none")).toBeNull();
    expect(resolveRoute("/welcome", "none")).toBeNull();
  });

  it("redirects profile and other pages to welcome when there is no profile", () => {
    expect(resolveRoute("/profile", "none")).toBe("/welcome");
    expect(resolveRoute("/ballot", "none")).toBe("/welcome");
    expect(resolveRoute("/ballot/amendment-87", "none")).toBe("/welcome");
  });

  it("treats an outdated profile like none", () => {
    expect(resolveRoute("/", "outdated")).toBeNull();
    expect(resolveRoute("/profile", "outdated")).toBe("/welcome");
    expect(resolveRoute("/ballot", "outdated")).toBe("/welcome");
  });

  it("sends root to the ballot for a complete profile and keeps welcome open for redo", () => {
    expect(resolveRoute("/", "complete")).toBe("/ballot");
    expect(resolveRoute("/welcome", "complete")).toBeNull();
    expect(resolveRoute("/profile", "complete")).toBeNull();
    expect(resolveRoute("/ballot", "complete")).toBeNull();
  });
});
