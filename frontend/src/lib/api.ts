import type { ComparisonResult, Profile, ProfileLocation } from "./types";

export type GeocodeErrorCode = "NOT_IN_CO" | "NO_MATCH" | "SERVICE_ERROR";

export const GEOCODE_MESSAGES: Record<GeocodeErrorCode, string> = {
  NOT_IN_CO: "This address is not in Colorado.",
  NO_MATCH: "We could not find that address. Check the spelling and try again.",
  SERVICE_ERROR: "The address service is not available. Try again.",
};

export const ASK_MESSAGES: Record<string, string> = {
  RATE_LIMITED: "Too many questions. Try again later.",
  HELPER_UNAVAILABLE: "The question helper is not available right now.",
  MODEL_ERROR: "The question helper is not available right now.",
};

export class GeocodeError extends Error {
  constructor(public code: GeocodeErrorCode) {
    super(GEOCODE_MESSAGES[code]);
  }
}

export class AskError extends Error {
  constructor(public code: string) {
    super(ASK_MESSAGES[code] ?? "The question helper is not available right now.");
  }
}

export const COMPARE_MESSAGES: Record<string, string> = {
  UNKNOWN_CONTEST: "We could not find this contest.",
  RATE_LIMITED: "Too many requests. Try again in a few minutes.",
  COMPARISON_UNAVAILABLE: "The comparison is not available right now.",
  COMPARISON_FAILED: "The comparison could not be completed. Try again later.",
  MODEL_REFUSED: "The comparison could not be completed. Try again later.",
};

export class CompareError extends Error {
  constructor(public code: string) {
    super(COMPARE_MESSAGES[code] ?? COMPARE_MESSAGES.COMPARISON_UNAVAILABLE);
  }
}

export const API_BASE = "/api";

export async function geocode(address: string, fetcher: typeof fetch = fetch): Promise<ProfileLocation> {
  let response: Response;
  try {
    response = await fetcher(`${API_BASE}/geocode`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ address }),
    });
  } catch {
    throw new GeocodeError("SERVICE_ERROR");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code = body?.detail?.code as GeocodeErrorCode | undefined;
    throw new GeocodeError(code && code in GEOCODE_MESSAGES ? code : "SERVICE_ERROR");
  }
  const data = await response.json();
  return {
    state: "CO",
    county_fips: data.county_fips,
    county_name: data.county_name,
    districts: {
      congressional: data.congressional,
      state_senate: data.state_senate,
      state_house: data.state_house,
    },
    geocoded_at: new Date().toISOString(),
  };
}

export interface AskTurn {
  role: "user" | "assistant";
  text: string;
}

export async function askHelper(
  input: { statementId: string; question: string; thread: AskTurn[] },
  onText: (text: string) => void,
  fetcher: typeof fetch = fetch,
): Promise<string> {
  let response: Response;
  try {
    response = await fetcher(`${API_BASE}/survey/ask`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ statement_id: input.statementId, question: input.question, thread: input.thread }),
    });
  } catch {
    throw new AskError("MODEL_ERROR");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new AskError(response.status === 429 ? "RATE_LIMITED" : (body?.detail?.code ?? "MODEL_ERROR"));
  }
  if (!response.body) {
    const text = await response.text();
    onText(text);
    return text;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let full = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    full += decoder.decode(value, { stream: true });
    onText(full);
  }
  full += decoder.decode();
  onText(full);
  return full;
}

export function districtsChanged(a: ProfileLocation, b: ProfileLocation): boolean {
  return (
    a.county_fips !== b.county_fips ||
    a.districts.congressional !== b.districts.congressional ||
    a.districts.state_senate !== b.districts.state_senate ||
    a.districts.state_house !== b.districts.state_house
  );
}

/** POST /compare: how the profile relates to the stored research for one contest. The profile goes in the body
 * only; the server keeps nothing. */
export async function compare(contestId: string, profile: Profile, fetcher: typeof fetch = fetch): Promise<ComparisonResult> {
  let response: Response;
  try {
    response = await fetcher(`${API_BASE}/compare`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ contest_id: contestId, profile }),
    });
  } catch {
    throw new CompareError("COMPARISON_UNAVAILABLE");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new CompareError(response.status === 429 ? "RATE_LIMITED" : (body?.detail?.code ?? "COMPARISON_UNAVAILABLE"));
  }
  return (await response.json()) as ComparisonResult;
}
