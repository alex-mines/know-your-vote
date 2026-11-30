import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { StorageUnavailableError, clearAll, saveProfile } from "../profileStore";
import {
  SAVED_KEY, bindSavedToProfile, clearSaved, getSavedContestIds, onSavedChange, parseSaved, saveContest,
  syncSavedWithProfile, unsaveContest, useSavedContests,
} from "../savedStore";
import { buildProfile } from "../scoring";
import type { ProfileLocation } from "../types";
import { LOCATION, allConservative } from "./helpers";

// LOCATION is congressional district 7.
const profileIn = (congressional: string) => {
  const location: ProfileLocation = { ...LOCATION, districts: { ...LOCATION.districts, congressional } };
  return buildProfile({ answers: allConservative(), context: { first_time_colorado_voter: null }, tiers: { guns: 1 }, location });
};
const stored = () => JSON.parse(window.localStorage.getItem(SAVED_KEY)!);
const storeRaw = (contest_ids: unknown, schema_version = 1) =>
  window.localStorage.setItem(SAVED_KEY, JSON.stringify({ schema_version, contest_ids, updated_at: "2026-11-26T00:00:00.000Z" }));

const SENATE = "co-2026-us-senate";
const HOUSE_7 = "co-2026-us-house-7";
const REGENT_7 = "co-2026-cu-regent-7";
const A87 = "co-2026-amendment-87";
const NN = "co-2026-proposition-nn";

describe("save and unsave", () => {
  it("starts empty", () => {
    expect(getSavedContestIds()).toEqual([]);
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
  });

  it("saves a contest on the ballot and writes the spec shape", () => {
    saveProfile(profileIn("7"));
    saveContest(A87);
    expect(getSavedContestIds()).toEqual([A87]);
    expect(stored()).toEqual({ schema_version: 1, contest_ids: [A87], updated_at: expect.stringMatching(/^\d{4}-\d{2}-\d{2}T/) });
  });

  it("stores IDs in ballot order, not save order", () => {
    saveProfile(profileIn("7"));
    for (const id of [NN, A87, HOUSE_7, SENATE]) saveContest(id);
    expect(getSavedContestIds()).toEqual([SENATE, HOUSE_7, A87, NN]);
    expect(stored().contest_ids).toEqual([SENATE, HOUSE_7, A87, NN]);
  });

  it("unsaves and keeps the rest", () => {
    saveProfile(profileIn("7"));
    saveContest(SENATE);
    saveContest(A87);
    unsaveContest(SENATE);
    expect(getSavedContestIds()).toEqual([A87]);
  });

  it("ignores an unknown ID, a contest off the ballot, and saving with no profile", () => {
    saveContest(SENATE);
    expect(getSavedContestIds()).toEqual([]);
    saveProfile(profileIn("7"));
    saveContest("co-2026-nothing");
    saveContest("co-2026-us-house-3");
    expect(getSavedContestIds()).toEqual([]);
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
  });

  it("clearSaved removes the key", () => {
    saveProfile(profileIn("7"));
    saveContest(SENATE);
    clearSaved();
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
    expect(getSavedContestIds()).toEqual([]);
  });
});

describe("stored data", () => {
  it.each([
    ["corrupt JSON", "{not json"],
    ["a number", "123"],
    ["null", "null"],
    ["no contest_ids", JSON.stringify({ schema_version: 1 })],
    ["another schema version", JSON.stringify({ schema_version: 2, contest_ids: [SENATE] })],
  ])("treats %s as an empty list without throwing", (_, raw) => {
    window.localStorage.setItem(SAVED_KEY, raw);
    expect(getSavedContestIds()).toEqual([]);
    expect(parseSaved(raw)).toEqual([]);
  });

  it("overwrites corrupt data on the next save", () => {
    window.localStorage.setItem(SAVED_KEY, "{not json");
    saveProfile(profileIn("7"));
    saveContest(SENATE);
    expect(stored().contest_ids).toEqual([SENATE]);
  });

  it("leaves unknown IDs and non-strings out of reads, and returns ballot order", () => {
    storeRaw([NN, "co-2026-gone", 7, SENATE, SENATE]);
    expect(getSavedContestIds()).toEqual([SENATE, NN]);
  });

  it("throws StorageUnavailableError when the write fails", () => {
    saveProfile(profileIn("7"));
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(() => saveContest(SENATE)).toThrow(StorageUnavailableError);
    spy.mockRestore();
  });
});

describe("syncSavedWithProfile", () => {
  it("drops contests that left the ballot after a district change", () => {
    saveProfile(profileIn("7"));
    for (const id of [SENATE, HOUSE_7, REGENT_7, A87]) saveContest(id);
    const dropped = syncSavedWithProfile(profileIn("3"));
    expect(dropped).toEqual([HOUSE_7, REGENT_7]);
    expect(getSavedContestIds()).toEqual([SENATE, A87]);
    expect(stored().contest_ids).toEqual([SENATE, A87]);
  });

  it("drops unknown IDs from the stored list", () => {
    storeRaw([SENATE, "co-2026-gone"]);
    expect(syncSavedWithProfile(profileIn("7"))).toEqual(["co-2026-gone"]);
    expect(stored().contest_ids).toEqual([SENATE]);
  });

  it("removes the list when the profile is cleared", () => {
    storeRaw([SENATE]);
    syncSavedWithProfile(null);
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
  });

  it("does not write or fire when nothing changed", () => {
    storeRaw([SENATE, A87]);
    const before = window.localStorage.getItem(SAVED_KEY);
    const listener = vi.fn();
    const off = onSavedChange(listener);
    expect(syncSavedWithProfile(profileIn("7"))).toEqual([]);
    syncSavedWithProfile(profileIn("3"));
    expect(window.localStorage.getItem(SAVED_KEY)).toBe(before);
    expect(listener).not.toHaveBeenCalled();
    off();
  });
});

describe("bindSavedToProfile", () => {
  it("syncs on bind, on a profile change, and on clear all", () => {
    saveProfile(profileIn("7"));
    saveContest(HOUSE_7);
    saveContest(SENATE);
    storeRaw([SENATE, HOUSE_7, "co-2026-gone"]);
    const unbind = bindSavedToProfile();
    expect(getSavedContestIds()).toEqual([SENATE, HOUSE_7]);
    expect(stored().contest_ids).toEqual([SENATE, HOUSE_7]);
    saveProfile(profileIn("3"));
    expect(getSavedContestIds()).toEqual([SENATE]);
    clearAll();
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
    unbind();
  });

  it("stops syncing after unbind", () => {
    saveProfile(profileIn("7"));
    saveContest(HOUSE_7);
    bindSavedToProfile()();
    saveProfile(profileIn("3"));
    expect(getSavedContestIds()).toEqual([HOUSE_7]);
  });
});

describe("onSavedChange", () => {
  it("fires on save, unsave, drop and clear, and not on no-op calls", () => {
    saveProfile(profileIn("7"));
    const listener = vi.fn();
    const off = onSavedChange(listener);
    saveContest(HOUSE_7);
    saveContest(HOUSE_7);
    unsaveContest(SENATE);
    expect(listener).toHaveBeenCalledTimes(1);
    saveContest(SENATE);
    unsaveContest(SENATE);
    syncSavedWithProfile(profileIn("3"));
    clearSaved();
    expect(listener).toHaveBeenCalledTimes(5);
    off();
    saveContest(SENATE);
    expect(listener).toHaveBeenCalledTimes(5);
  });
});

describe("useSavedContests", () => {
  it("is ready on the client and updates on save and unsave", () => {
    saveProfile(profileIn("7"));
    const { result } = renderHook(() => useSavedContests());
    expect(result.current).toEqual({ ids: [], ready: true });
    act(() => saveContest(A87));
    act(() => saveContest(SENATE));
    expect(result.current.ids).toEqual([SENATE, A87]);
    act(() => unsaveContest(A87));
    expect(result.current.ids).toEqual([SENATE]);
  });

  it("reacts to storage events from another tab", () => {
    const { result } = renderHook(() => useSavedContests());
    act(() => {
      storeRaw([NN]);
      window.dispatchEvent(new StorageEvent("storage", { key: SAVED_KEY }));
    });
    expect(result.current.ids).toEqual([NN]);
  });

  it("keeps a stable ids reference between unrelated renders", () => {
    storeRaw([SENATE]);
    const { result, rerender } = renderHook(() => useSavedContests());
    const first = result.current.ids;
    rerender();
    expect(result.current.ids).toBe(first);
  });
});
