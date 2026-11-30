"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "./api";

// The "Researched" badge lookup (BALLOTVIEW_SPEC.md section 8.6).
export const BADGE_TIMEOUT_MS = 10_000;

/** True only on a 200. cached_only=1 never starts a build. Every failure is false, with no error shown. */
export async function hasCachedResearch(id: string, signal: AbortSignal, fetcher: typeof fetch = fetch): Promise<boolean> {
  try {
    const response = await fetcher(`${API_BASE}/research/${encodeURIComponent(id)}?cached_only=1`, { signal });
    // Only the status matters. Dropping the body frees the connection for the next contest.
    response.body?.cancel().catch(() => {});
    return response.status === 200;
  } catch {
    return false;
  }
}

/** The IDs with a cached result. One call per contest, after render; each badge appears as its call returns. */
export function useResearched(ids: string[]): Set<string> {
  const [found, setFound] = useState<Set<string>>(() => new Set());
  const key = ids.join(",");

  useEffect(() => {
    if (!key) return;
    const unmounted = new AbortController();
    for (const id of key.split(",")) {
      const signal = AbortSignal.any([unmounted.signal, AbortSignal.timeout(BADGE_TIMEOUT_MS)]);
      hasCachedResearch(id, signal).then((cached) => {
        if (cached && !unmounted.signal.aborted) setFound((current) => new Set(current).add(id));
      });
    }
    return () => unmounted.abort();
  }, [key]);

  return found;
}
