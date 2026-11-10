import { describe, expect, it, vi } from "vitest";
import { AskError, GEOCODE_MESSAGES, GeocodeError, askHelper, districtsChanged, geocode } from "../api";
import { LOCATION } from "./helpers";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("geocode", () => {
  it("maps a successful response to a profile location without any address", async () => {
    const fetcher = vi.fn().mockResolvedValue(
      json(200, { state: "CO", county_fips: "08059", county_name: "Jefferson", congressional: "7", state_senate: "20", state_house: "23" }),
    );
    const location = await geocode("123 Main St", fetcher);
    expect(location).toMatchObject({ state: "CO", county_fips: "08059", districts: { congressional: "7" } });
    expect(JSON.stringify(location)).not.toContain("123 Main");
    expect(fetcher.mock.calls[0][0]).toBe("/api/geocode");
  });

  it.each([
    [422, "NOT_IN_CO"],
    [404, "NO_MATCH"],
    [502, "SERVICE_ERROR"],
  ])("maps status %s to %s with the spec message", async (status, code) => {
    const fetcher = vi.fn().mockResolvedValue(json(status, { detail: { code } }));
    await expect(geocode("x", fetcher)).rejects.toMatchObject({ code, message: GEOCODE_MESSAGES[code as keyof typeof GEOCODE_MESSAGES] });
  });

  it("maps network failure and unknown errors to SERVICE_ERROR", async () => {
    await expect(geocode("x", vi.fn().mockRejectedValue(new Error("down")))).rejects.toBeInstanceOf(GeocodeError);
    await expect(geocode("x", vi.fn().mockResolvedValue(json(500, "oops")))).rejects.toMatchObject({ code: "SERVICE_ERROR" });
  });

  it("uses the exact spec messages", () => {
    expect(GEOCODE_MESSAGES.NOT_IN_CO).toBe("This address is not in Colorado.");
    expect(GEOCODE_MESSAGES.NO_MATCH).toBe("We could not find that address. Check the spelling and try again.");
    expect(GEOCODE_MESSAGES.SERVICE_ERROR).toBe("The address service is not available. Try again.");
  });
});

describe("askHelper", () => {
  function streamed(chunks: string[]) {
    const encoder = new TextEncoder();
    return new Response(new ReadableStream({
      start(controller) {
        chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
        controller.close();
      },
    }), { status: 200 });
  }

  it("streams text to the callback and returns the full reply", async () => {
    const seen: string[] = [];
    const fetcher = vi.fn().mockResolvedValue(streamed(["Agree ", "means more."]));
    const full = await askHelper({ statementId: "s02", question: "What is TABOR?", thread: [] }, (t) => seen.push(t), fetcher);
    expect(full).toBe("Agree means more.");
    expect(seen).toContain("Agree ");
    const body = JSON.parse(fetcher.mock.calls[0][1].body);
    expect(body).toEqual({ statement_id: "s02", question: "What is TABOR?", thread: [] });
  });

  it("shows the spec message on a 429 even without an error code", async () => {
    const fetcher = vi.fn().mockResolvedValue(json(429, { detail: "Too Many Requests" }));
    await expect(askHelper({ statementId: "s01", question: "q", thread: [] }, () => {}, fetcher)).rejects.toMatchObject({
      message: "Too many questions. Try again later.",
    });
  });

  it("maps network failure to an AskError", async () => {
    await expect(askHelper({ statementId: "s01", question: "q", thread: [] }, () => {}, vi.fn().mockRejectedValue(new Error("x")))).rejects.toBeInstanceOf(AskError);
  });
});

describe("districtsChanged", () => {
  it("is false for identical locations and true when county or any district differs", () => {
    expect(districtsChanged(LOCATION, { ...LOCATION })).toBe(false);
    expect(districtsChanged(LOCATION, { ...LOCATION, county_fips: "08001" })).toBe(true);
    expect(districtsChanged(LOCATION, { ...LOCATION, districts: { ...LOCATION.districts, state_house: "1" } })).toBe(true);
    expect(districtsChanged(LOCATION, { ...LOCATION, districts: { ...LOCATION.districts, state_senate: "1" } })).toBe(true);
    expect(districtsChanged(LOCATION, { ...LOCATION, districts: { ...LOCATION.districts, congressional: "1" } })).toBe(true);
  });
});
