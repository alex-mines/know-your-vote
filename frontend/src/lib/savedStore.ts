"use client";

import { useMemo, useSyncExternalStore } from "react";
import { CONTESTS, contestsFor, getContest } from "./contests";
import { StorageUnavailableError, getProfile, onProfileChange } from "./profileStore";
import type { Profile } from "./types";

// The saved list (BALLOTVIEW_SPEC.md sections 5.3, 6 and 8.4). Only the Ballot View writes it.
export const SAVED_KEY = "kyv.ballot.saved.v1";
export const SAVED_SCHEMA_VERSION = 1;

interface SavedList {
  schema_version: number;
  contest_ids: string[];
  updated_at: string;
}

type Listener = () => void;
const listeners = new Set<Listener>();

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function read(): string | null {
  try {
    return storage()?.getItem(SAVED_KEY) ?? null;
  } catch {
    return null;
  }
}

function emit(): void {
  listeners.forEach((l) => l());
}

/** Known IDs in ballot order, without duplicates. */
function inBallotOrder(ids: Iterable<string>): string[] {
  const wanted = new Set(ids);
  return CONTESTS.filter((c) => wanted.has(c.id)).map((c) => c.id);
}

/** The stored IDs as written. Missing, corrupt or wrong-version data is an empty list (section 12). */
export function parseSaved(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const data = JSON.parse(raw) as Partial<SavedList> | null;
    if (!data || data.schema_version !== SAVED_SCHEMA_VERSION || !Array.isArray(data.contest_ids)) return [];
    return data.contest_ids.filter((id): id is string => typeof id === "string");
  } catch {
    return [];
  }
}

function writeIds(ids: string[]): void {
  const list: SavedList = { schema_version: SAVED_SCHEMA_VERSION, contest_ids: inBallotOrder(ids), updated_at: new Date().toISOString() };
  try {
    const store = storage();
    if (!store) throw new StorageUnavailableError();
    store.setItem(SAVED_KEY, JSON.stringify(list));
  } catch {
    throw new StorageUnavailableError();
  }
  emit();
}

/** Saved contest IDs in ballot order. Unknown IDs are left out. */
export function getSavedContestIds(): string[] {
  return inBallotOrder(parseSaved(read()));
}

function ballotIds(profile: Profile | null): Set<string> {
  return new Set(profile ? contestsFor(profile.location.districts).map((c) => c.id) : []);
}

/** Adds a contest on the current profile's ballot. Anything else is ignored (section 6, contract 3). */
export function saveContest(id: string): void {
  const saved = getSavedContestIds();
  if (saved.includes(id) || !ballotIds(getProfile()).has(id)) return;
  writeIds([...saved, id]);
}

export function unsaveContest(id: string): void {
  const saved = getSavedContestIds();
  if (!saved.includes(id)) return;
  writeIds(saved.filter((s) => s !== id));
}

export function clearSaved(): void {
  try {
    storage()?.removeItem(SAVED_KEY);
  } catch {
    // nothing to remove when storage is blocked
  }
  emit();
}

/**
 * Section 8.4 step 4. A null profile (cleared) removes the list. Otherwise IDs that are unknown or not on
 * the profile's ballot are dropped. Writes and fires only when something changed. Returns the dropped IDs.
 */
export function syncSavedWithProfile(profile: Profile | null): string[] {
  const stored = parseSaved(read());
  if (!profile) {
    if (read() !== null) clearSaved();
    return stored;
  }
  const onBallot = ballotIds(profile);
  const kept = inBallotOrder(stored.filter((id) => onBallot.has(id) && getContest(id) !== null));
  const dropped = stored.filter((id) => !kept.includes(id));
  if (dropped.length > 0) writeIds(kept);
  return dropped;
}

/** Runs the sync now and on every profile change. The Ballot View page calls this once, on the client. */
export function bindSavedToProfile(): () => void {
  syncSavedWithProfile(getProfile());
  return onProfileChange(() => syncSavedWithProfile(getProfile()));
}

let storageBound = false;

function bindStorageEvents(): void {
  if (storageBound || typeof window === "undefined") return;
  storageBound = true;
  window.addEventListener("storage", (event: StorageEvent) => {
    if (event.key === null || event.key === SAVED_KEY) emit();
  });
}

/** Fires on save, unsave, drop and clear, and when another tab changes the list. */
export function onSavedChange(callback: Listener): () => void {
  bindStorageEvents();
  listeners.add(callback);
  return () => {
    listeners.delete(callback);
  };
}

export function useSavedContests(): { ids: string[]; ready: boolean } {
  const raw = useSyncExternalStore<string | null | undefined>(onSavedChange, read, () => undefined);
  return useMemo(() => {
    if (raw === undefined) return { ids: [], ready: false };
    return { ids: inBallotOrder(parseSaved(raw)), ready: true };
  }, [raw]);
}
