// Client for POST /chat (RESEARCH_SPEC.md section 9): one contest, a question and the thread so far, answered as
// a Server-Sent Events stream of status, delta, sources, done and error events. Never send the profile,
// districts or saved list: the backend's request model rejects extra fields.

import { API_BASE } from "./api";

export const MAX_QUESTION = 500;
export const MAX_THREAD_TURNS = 6; // the backend's limit: 3 earlier questions and their answers
export const MAX_TURN_CHARS = 2000; // the backend's limit per earlier turn (chat.py MAX_TURN_CHARS)

export type ChatStatus = "researching" | "searching" | "answering";

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface ChatSource {
  id: string;
  url: string;
  title: string;
  outlet: string;
  domain: string;
  kind: string;
  lean: string;
  lean_provenance: string;
  lean_url: string | null;
  published_at: string | null;
  retrieved_at: string;
}

export interface ChatCitation {
  source_id: string;
  quote: string;
  verified: boolean;
}

export interface ChatSources {
  sources: ChatSource[];
  citations: ChatCitation[];
  unverified_markers: string[];
}

export interface ChatAnswer {
  text: string;
  sources: ChatSources | null;
}

export interface ChatHandlers {
  onStatus?: (state: ChatStatus) => void;
  onText?: (text: string) => void;
  onSources?: (sources: ChatSources) => void;
}

const UNAVAILABLE = "The chat is not available right now. Try again later.";

export const CHAT_MESSAGES: Record<string, string> = {
  UNKNOWN_CONTEST: "This contest is not on the 2026 ballot list.",
  RATE_LIMITED: "Too many questions. Try again in a few minutes.",
  BAD_REQUEST: "That question could not be sent. Shorten it or start a new conversation.",
  BUILD_PENDING: "Research for this contest is still running. Try again in a few minutes.",
  RESEARCH_FAILED: "Research for this contest could not be finished. Try again later.",
  RESEARCH_UNAVAILABLE: UNAVAILABLE,
  CHAT_UNAVAILABLE: UNAVAILABLE,
  MODEL_REFUSED: "The chat could not answer this question. Try asking it another way.",
  MODEL_ERROR: "The answer was cut off. Try again, or ask a narrower question.",
  CHAT_FAILED: UNAVAILABLE,
  NETWORK_ERROR: "The chat could not be reached. Check your connection and try again.",
};

/** A failed request or an error event. `partial` is the answer text that arrived before the error, if any. */
export class ChatError extends Error {
  constructor(
    public code: string,
    public partial = "",
  ) {
    super(CHAT_MESSAGES[code] ?? UNAVAILABLE);
  }
}

export interface SseEvent {
  event: string;
  data: string;
}

/**
 * Splits buffered stream text into complete events. Returns the events and the unfinished rest, which the
 * caller keeps for the next chunk. Accepts "\n" and "\r\n" line ends; lines starting with ":" are comments.
 */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SseEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    if (data.length) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

/**
 * One earlier turn as the backend accepts it. An answer goes back without its [sN] markers (the backend strips
 * them anyway, RESEARCH_SPEC.md 9.2 rule 7) and is cut to MAX_TURN_CHARS: the backend rejects a longer turn
 * with a 422, and the whole thread with it (review of #10).
 */
export function threadTurn(turn: ChatTurn): ChatTurn {
  const stripped = turn.role === "assistant" ? turn.text.replace(/ ?\[s\d+\]/g, "").trim() : turn.text.trim();
  const text = stripped || turn.text.trim();
  return { role: turn.role, text: text.length > MAX_TURN_CHARS ? `${text.slice(0, MAX_TURN_CHARS - 1).trimEnd()}…` : text };
}

/** The thread to send with the next question: the most recent whole exchanges within the backend's limits. */
export function trimThread(thread: ChatTurn[]): ChatTurn[] {
  const pairs = thread.length - (thread.length % 2);
  return thread.slice(0, pairs).slice(-MAX_THREAD_TURNS).map(threadTurn);
}

async function errorCode(response: Response): Promise<string> {
  if (response.status === 429) return "RATE_LIMITED";
  if (response.status === 422) return "BAD_REQUEST";
  const body = await response.json().catch(() => null);
  const code = body?.detail?.code;
  return typeof code === "string" ? code : "CHAT_FAILED";
}

/**
 * Asks one question about one contest and streams the answer. `onText` gets the whole answer so far, with
 * its [sN] markers. Resolves when the stream sends `done`; throws ChatError on an HTTP error, an `error`
 * event, or a stream that ends without either.
 */
export async function streamChat(
  input: { contestId: string; question: string; thread: ChatTurn[] },
  handlers: ChatHandlers = {},
  options: { fetcher?: typeof fetch; signal?: AbortSignal } = {},
): Promise<ChatAnswer> {
  const fetcher = options.fetcher ?? fetch;
  let response: Response;
  try {
    response = await fetcher(`${API_BASE}/chat`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: JSON.stringify({ contest_id: input.contestId, question: input.question, thread: trimThread(input.thread) }),
      signal: options.signal,
    });
  } catch (caught) {
    if (options.signal?.aborted) throw caught;
    throw new ChatError("NETWORK_ERROR");
  }
  if (!response.ok) throw new ChatError(await errorCode(response));
  if (!response.body) throw new ChatError("CHAT_FAILED");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  let sources: ChatSources | null = null;

  const handle = (event: SseEvent): "done" | undefined => {
    let data: Record<string, unknown> = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      return undefined;
    }
    if (event.event === "status" && typeof data.state === "string") {
      handlers.onStatus?.(data.state as ChatStatus);
    } else if (event.event === "delta" && typeof data.text === "string") {
      text += data.text;
      handlers.onText?.(text);
    } else if (event.event === "sources") {
      sources = {
        sources: Array.isArray(data.sources) ? (data.sources as ChatSource[]) : [],
        citations: Array.isArray(data.citations) ? (data.citations as ChatCitation[]) : [],
        unverified_markers: Array.isArray(data.unverified_markers) ? (data.unverified_markers as string[]) : [],
      };
      handlers.onSources?.(sources);
    } else if (event.event === "error") {
      throw new ChatError(typeof data.code === "string" ? data.code : "CHAT_FAILED", text);
    } else if (event.event === "done") {
      return "done";
    }
    return undefined;
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += done ? decoder.decode() + "\n\n" : decoder.decode(value, { stream: true });
      const parsed = parseSse(buffer);
      buffer = parsed.rest;
      for (const event of parsed.events) {
        if (handle(event) === "done") {
          await reader.cancel().catch(() => undefined);
          return { text, sources };
        }
      }
      if (done) break;
    }
  } catch (caught) {
    if (caught instanceof ChatError || options.signal?.aborted) throw caught;
    throw new ChatError("NETWORK_ERROR", text);
  }
  throw new ChatError("CHAT_FAILED", text);
}

export type AnswerPart =
  | { kind: "text"; text: string; bold: boolean }
  | { kind: "marker"; sourceId: string };

/**
 * The answer text split into text and [sN] markers, so markers can be shown as links to their sources. The
 * model sometimes writes **bold** (live check 2026-11-29): those spans come back with `bold` set and without
 * the asterisks. An unclosed ** while the answer is still streaming stays as text until it closes.
 */
export function answerParts(text: string): AnswerPart[] {
  const pieces = text.split(/(\[s\d+\]|\*\*)/); // odd pieces are markers or **
  const pairs = pieces.filter((piece, i) => i % 2 === 1 && piece === "**").length;
  let usable = pairs - (pairs % 2); // a ** with no partner stays as text
  let bold = false;
  const parts: AnswerPart[] = [];
  const pushText = (value: string) => {
    const previous = parts.at(-1);
    if (previous?.kind === "text" && previous.bold === bold) previous.text += value;
    else if (value) parts.push({ kind: "text", text: value, bold });
  };
  for (const [i, piece] of pieces.entries()) {
    if (i % 2 === 0) pushText(piece);
    else if (piece !== "**") parts.push({ kind: "marker", sourceId: piece.slice(1, -1) });
    else if (usable > 0) {
      usable -= 1;
      bold = !bold;
    } else pushText(piece);
  }
  return parts;
}

const LEAN_LABELS: Record<string, string> = {
  left: "Left",
  lean_left: "Lean left",
  center: "Center",
  lean_right: "Lean right",
  right: "Right",
};

/** True for a lean rated by AllSides. The backend's provenance reads "AllSides, checked 2026-11-12" or "none". */
export function isRated(source: Pick<ChatSource, "lean" | "lean_provenance">): boolean {
  return source.lean in LEAN_LABELS && source.lean_provenance.toLowerCase().startsWith("allsides");
}

/** "Lean left (AllSides)" for a rated source; "Not rated" otherwise. Unrated never means center. */
export function leanLabel(source: Pick<ChatSource, "lean" | "lean_provenance">): string {
  return isRated(source) ? `${LEAN_LABELS[source.lean]} (AllSides)` : "Not rated";
}

const KIND_LABELS: Record<string, string> = {
  official: "Official",
  nonpartisan_reference: "Nonpartisan reference",
  campaign: "Campaign",
  news: "News",
  advocacy: "Advocacy",
  other: "Other",
};

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? "Other";
}

export const ALLSIDES_ATTRIBUTION =
  "AllSides Media Bias Ratings by AllSides.com are licensed under a Creative Commons Attribution-NonCommercial 4.0 International License.";
export const ALLSIDES_LICENSE_URL = "https://creativecommons.org/licenses/by-nc/4.0/";
export const ALLSIDES_RATINGS_URL = "https://www.allsides.com/media-bias/media-bias-ratings";
