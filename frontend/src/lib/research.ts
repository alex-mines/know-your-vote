"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "./api";
import type { ResearchBalance, ResearchClaim, ResearchConflict, ResearchGap, ResearchSource } from "./types";

// The stored research for the Detail View (RESEARCH_SPEC.md sections 5 and 11). Mirrors
// app.research.models.ResearchResult. Only the fields the page shows are typed. The outcome is left out on
// purpose: the Detail View shows no election result.

export interface ResearchParty {
  name: string;
  kind: "issue_committee" | "organization" | "person" | "other";
  claims: ResearchClaim[];
}

export interface ResearchMeasure {
  number: string;
  title: string;
  summary: ResearchClaim[];
  yes_effect: ResearchClaim[];
  no_effect: ResearchClaim[];
  fiscal_impact: ResearchClaim[];
  supporters: ResearchParty[];
  opponents: ResearchParty[];
  arguments_for: ResearchClaim[];
  arguments_against: ResearchClaim[];
  topic_ids: string[];
  full_text_url: string | null;
}

export interface ResearchPosition {
  issue_label: string;
  topic_ids: string[];
  claims: ResearchClaim[];
}

export interface ResearchCandidate {
  candidate_id: string;
  name: string;
  party: string | null;
  incumbent: boolean | null;
  website: string | null;
  bio: ResearchClaim[];
  positions: ResearchPosition[];
  news: string[];
}

export interface ResearchResult {
  schema_version: 2;
  contest_id: string;
  contest_type: "candidate" | "measure";
  built_at: string;
  candidate: { office: string; candidates: ResearchCandidate[] } | null;
  measure: ResearchMeasure | null;
  gaps: ResearchGap[];
  conflicts: ResearchConflict[];
  balance: ResearchBalance;
  sources: ResearchSource[];
}

/** The cached result, or null on anything but a 200. cached_only=1 never starts a build. */
export async function fetchResearch(id: string, signal?: AbortSignal, fetcher: typeof fetch = fetch): Promise<ResearchResult | null> {
  try {
    const response = await fetcher(`${API_BASE}/research/${encodeURIComponent(id)}?cached_only=1`, { signal });
    if (response.status !== 200) {
      response.body?.cancel().catch(() => {});
      return null;
    }
    return (await response.json()) as ResearchResult;
  } catch {
    return null;
  }
}

export type ResearchState = { status: "loading" } | { status: "missing" } | { status: "ready"; result: ResearchResult };

export function useResearch(id: string, fetcher?: typeof fetch): ResearchState {
  const [loaded, setLoaded] = useState<{ id: string; result: ResearchResult | null } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchResearch(id, controller.signal, fetcher).then((result) => {
      if (!controller.signal.aborted) setLoaded({ id, result });
    });
    return () => controller.abort();
  }, [id, fetcher]);

  if (!loaded || loaded.id !== id) return { status: "loading" };
  return loaded.result ? { status: "ready", result: loaded.result } : { status: "missing" };
}
