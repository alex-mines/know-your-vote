"use client";

import { useMemo, useSyncExternalStore } from "react";
import { importanceUnsureIds } from "./scoring";
import type { Profile, ProfileStatus, SurveyDraft } from "./types";

export const PROFILE_KEY = "kyv.profile.v1";
export const DRAFT_KEY = "kyv.survey.draft.v1";
export const SCHEMA_VERSION = 1;

export class StorageUnavailableError extends Error {
  constructor() {
    super("Browser storage is not available.");
    this.name = "StorageUnavailableError";
  }
}

type Listener = () => void;
const profileListeners = new Set<Listener>();
const anyListeners = new Set<Listener>();

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function storageAvailable(): boolean {
  const store = storage();
  if (!store) return false;
  try {
    const probe = "kyv.probe";
    store.setItem(probe, "1");
    store.removeItem(probe);
    return true;
  } catch {
    return false;
  }
}

function read(key: string): string | null {
  try {
    return storage()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    const store = storage();
    if (!store) throw new StorageUnavailableError();
    store.setItem(key, value);
  } catch {
    throw new StorageUnavailableError();
  }
}

function remove(key: string): void {
  try {
    storage()?.removeItem(key);
  } catch {
    // nothing to remove when storage is blocked
  }
}

function emit(profileChanged: boolean): void {
  anyListeners.forEach((l) => l());
  if (profileChanged) profileListeners.forEach((l) => l());
}

export function parseProfile(raw: string | null): { status: ProfileStatus; profile: Profile | null } {
  if (!raw) return { status: "none", profile: null };
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return { status: "none", profile: null };
  }
  if (!data || typeof data !== "object") return { status: "none", profile: null };
  const candidate = data as Partial<Profile>;
  if (candidate.schema_version !== SCHEMA_VERSION) return { status: "outdated", profile: null };
  const valid =
    candidate.status === "complete" &&
    Array.isArray(candidate.answers) &&
    Array.isArray(candidate.topics) &&
    !!candidate.location &&
    !!candidate.axes;
  if (!valid) return { status: "none", profile: null };
  const profile = candidate as Profile;
  if (!Array.isArray(profile.importance_unsure)) {
    profile.importance_unsure = importanceUnsureIds(profile.topics);
  }
  return { status: "complete", profile };
}

export function getProfile(): Profile | null {
  return parseProfile(read(PROFILE_KEY)).profile;
}

export function getProfileStatus(): ProfileStatus {
  return parseProfile(read(PROFILE_KEY)).status;
}

export function saveProfile(profile: Profile): void {
  write(PROFILE_KEY, JSON.stringify(profile));
  emit(true);
}

export function clearAll(): void {
  remove(PROFILE_KEY);
  remove(DRAFT_KEY);
  emit(true);
}

export function getDraft(): SurveyDraft | null {
  const raw = read(DRAFT_KEY);
  if (!raw) return null;
  try {
    const data = JSON.parse(raw) as Partial<SurveyDraft>;
    if (!data || data.schema_version !== SCHEMA_VERSION) {
      remove(DRAFT_KEY);
      return null;
    }
    return data as SurveyDraft;
  } catch {
    remove(DRAFT_KEY);
    return null;
  }
}

export function saveDraft(draft: SurveyDraft): void {
  write(DRAFT_KEY, JSON.stringify(draft));
  emit(false);
}

export function clearDraft(): void {
  remove(DRAFT_KEY);
  emit(false);
}

export function onProfileChange(callback: Listener): () => void {
  bindStorageEvents();
  profileListeners.add(callback);
  return () => profileListeners.delete(callback);
}

let storageBound = false;

function bindStorageEvents(): void {
  if (storageBound || typeof window === "undefined") return;
  storageBound = true;
  window.addEventListener("storage", (event: StorageEvent) => {
    if (event.key === null || event.key === PROFILE_KEY || event.key === DRAFT_KEY) {
      emit(event.key === null || event.key === PROFILE_KEY);
    }
  });
}

function subscribe(listener: Listener): () => void {
  bindStorageEvents();
  anyListeners.add(listener);
  return () => {
    anyListeners.delete(listener);
  };
}

export function useProfile(): { profile: Profile | null; status: ProfileStatus; ready: boolean } {
  const raw = useSyncExternalStore<string | null | undefined>(
    subscribe,
    () => read(PROFILE_KEY),
    () => undefined,
  );
  return useMemo(() => {
    if (raw === undefined) return { profile: null, status: "none" as ProfileStatus, ready: false };
    const parsed = parseProfile(raw);
    return { ...parsed, ready: true };
  }, [raw]);
}
