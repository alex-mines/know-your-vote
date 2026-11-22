import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  DRAFT_KEY, PROFILE_KEY, StorageUnavailableError, clearAll, clearDraft, getDraft, getProfile,
  getProfileStatus, onProfileChange, parseProfile, saveDraft, saveProfile, storageAvailable, useProfile,
} from "../profileStore";
import { buildProfile } from "../scoring";
import { newDraft } from "../surveyFlow";
import { LOCATION, allConservative } from "./helpers";

const profile = () => buildProfile({ answers: allConservative(), context: { first_time_colorado_voter: null }, tiers: { guns: 1 }, location: LOCATION });

describe("profile store", () => {
  it("returns null when nothing is saved", () => {
    expect(getProfile()).toBeNull();
    expect(getProfileStatus()).toBe("none");
  });

  it("round-trips a saved profile", () => {
    saveProfile(profile());
    expect(getProfile()?.profile_hash).toBe(profile().profile_hash);
    expect(getProfileStatus()).toBe("complete");
  });

  it("treats corrupt JSON as no profile without throwing", () => {
    window.localStorage.setItem(PROFILE_KEY, "{not json");
    expect(getProfile()).toBeNull();
    expect(getProfileStatus()).toBe("none");
  });

  it("treats non-object JSON and wrong shapes as no profile", () => {
    expect(parseProfile("123").status).toBe("none");
    expect(parseProfile("null").status).toBe("none");
    expect(parseProfile(JSON.stringify({ schema_version: 1, status: "complete" })).status).toBe("none");
  });

  it("fills importance_unsure for profiles saved before the field existed", () => {
    const { importance_unsure, ...legacy } = buildProfile({
      answers: allConservative(), context: { first_time_colorado_voter: null }, tiers: { guns: 1 }, location: LOCATION,
    });
    expect(importance_unsure.length).toBeGreaterThan(0);
    window.localStorage.setItem(PROFILE_KEY, JSON.stringify(legacy));
    expect(getProfile()!.importance_unsure).toEqual(importance_unsure);
  });

  it("flags an older schema version as outdated", () => {
    window.localStorage.setItem(PROFILE_KEY, JSON.stringify({ schema_version: 0 }));
    expect(getProfile()).toBeNull();
    expect(getProfileStatus()).toBe("outdated");
  });

  it("fires onProfileChange on save and clear but not on draft writes", () => {
    const listener = vi.fn();
    const off = onProfileChange(listener);
    saveDraft(newDraft());
    expect(listener).not.toHaveBeenCalled();
    saveProfile(profile());
    expect(listener).toHaveBeenCalledTimes(1);
    clearAll();
    expect(listener).toHaveBeenCalledTimes(2);
    off();
    saveProfile(profile());
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it("clearAll removes both the profile and the draft", () => {
    saveProfile(profile());
    saveDraft(newDraft());
    clearAll();
    expect(window.localStorage.getItem(PROFILE_KEY)).toBeNull();
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("stores drafts and discards drafts with a different schema version", () => {
    saveDraft({ ...newDraft(), index: 3 });
    expect(getDraft()?.index).toBe(3);
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ schema_version: 9 }));
    expect(getDraft()).toBeNull();
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("discards a corrupt draft", () => {
    window.localStorage.setItem(DRAFT_KEY, "oops");
    expect(getDraft()).toBeNull();
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("clearDraft leaves the profile alone", () => {
    saveProfile(profile());
    saveDraft(newDraft());
    clearDraft();
    expect(getProfile()).not.toBeNull();
    expect(getDraft()).toBeNull();
  });

  it("throws StorageUnavailableError when writes fail", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(() => saveProfile(profile())).toThrow(StorageUnavailableError);
    expect(storageAvailable()).toBe(false);
    spy.mockRestore();
    expect(storageAvailable()).toBe(true);
  });
});

describe("useProfile", () => {
  it("is ready on the client and updates after save and clear", () => {
    const { result } = renderHook(() => useProfile());
    expect(result.current).toMatchObject({ ready: true, status: "none", profile: null });
    act(() => saveProfile(profile()));
    expect(result.current.status).toBe("complete");
    expect(result.current.profile?.schema_version).toBe(1);
    act(() => clearAll());
    expect(result.current.status).toBe("none");
  });

  it("reacts to storage events from another tab", () => {
    const { result } = renderHook(() => useProfile());
    act(() => {
      window.localStorage.setItem(PROFILE_KEY, JSON.stringify(profile()));
      window.dispatchEvent(new StorageEvent("storage", { key: PROFILE_KEY }));
    });
    expect(result.current.status).toBe("complete");
  });

  it("keeps a stable profile reference between unrelated renders", () => {
    saveProfile(profile());
    const { result, rerender } = renderHook(() => useProfile());
    const first = result.current.profile;
    rerender();
    expect(result.current.profile).toBe(first);
  });
});
