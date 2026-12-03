"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import {
  ALLSIDES_ATTRIBUTION,
  ALLSIDES_LICENSE_URL,
  ALLSIDES_RATINGS_URL,
  type ChatCitation,
  ChatError,
  type ChatSources,
  type ChatStatus,
  type ChatTurn,
  MAX_QUESTION,
  answerParts,
  isRated,
  kindLabel,
  leanLabel,
  streamChat,
} from "@/lib/chat";

// The chat panel for one contest (RESEARCH_SPEC.md section 9). The page that hosts it passes the contest; a
// new contest starts a new conversation, because POST /chat keeps one thread per contest. The conversation is
// not stored and resets on reload.

const SENDING = "Sending your question...";

const STATUS_TEXT: Record<ChatStatus, string> = {
  researching: "Researching this contest. The first question about a contest can take a few minutes.",
  searching: "Searching the web...",
  answering: "Writing the answer...",
};

interface Exchange {
  question: string;
  answer: string;
  sources: ChatSources | null;
  error: string | null;
  done: boolean;
}

interface Props {
  contestId: string;
  contestTitle: string;
  fetcher?: typeof fetch;
}

export function ChatPanel({ contestId, contestTitle, fetcher }: Props) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [question, setQuestion] = useState("");
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const latest = useRef<HTMLLIElement | null>(null);

  useEffect(() => {
    setExchanges([]);
    setQuestion("");
    setStatus(null);
    setBusy(false);
    return () => abort.current?.abort();
  }, [contestId]);

  // Bring each new question into view once; the answer then grows below it without moving the page.
  useEffect(() => {
    latest.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  }, [exchanges.length]);

  function update(index: number, change: Partial<Exchange>) {
    setExchanges((prev) => prev.map((e, i) => (i === index ? { ...e, ...change } : e)));
  }

  async function ask() {
    const text = question.trim();
    if (!text || busy) return;
    // Only finished exchanges go back as the thread; a failed one is shown but not sent.
    const thread: ChatTurn[] = exchanges
      .filter((e) => e.done && !e.error)
      .flatMap((e) => [
        { role: "user" as const, text: e.question },
        { role: "assistant" as const, text: e.answer },
      ]);
    const index = exchanges.length;
    setExchanges((prev) => [...prev, { question: text, answer: "", sources: null, error: null, done: false }]);
    setQuestion("");
    setBusy(true);
    setStatus(null);
    const controller = new AbortController();
    abort.current = controller;
    try {
      const result = await streamChat(
        { contestId, question: text, thread },
        {
          onStatus: setStatus,
          onText: (answer) => update(index, { answer }),
          onSources: (sources) => update(index, { sources }),
        },
        { fetcher, signal: controller.signal },
      );
      update(index, { answer: result.text, sources: result.sources, done: true });
    } catch (caught) {
      if (controller.signal.aborted) return;
      const error = caught instanceof ChatError ? caught : new ChatError("CHAT_FAILED");
      update(index, { answer: error.partial, error: error.message, done: true });
    } finally {
      if (!controller.signal.aborted) {
        setBusy(false);
        setStatus(null);
      }
    }
  }

  const rated = exchanges.some((e) => e.sources?.sources.some(isRated));

  return (
    <section className="card stack chat-panel" aria-labelledby="chat-title">
      <div>
        <h2 id="chat-title">Ask about {contestTitle}</h2>
        <p className="hint">
          Answers come from this contest&apos;s sourced research, and every fact links to its source. The chat does
          not see your survey answers and never recommends how to vote.
        </p>
      </div>

      {exchanges.length > 0 && (
        <ol className="chat-log">
          {exchanges.map((exchange, index) => (
            <li key={index} className="chat-exchange" ref={index === exchanges.length - 1 ? latest : undefined}>
              <p className="chat-question">
                <span className="sr-only">You asked:</span> {exchange.question}
              </p>
              <Answer exchange={exchange} index={index} />
            </li>
          ))}
        </ol>
      )}

      {busy && (
        <p className="hint chat-status" role="status">
          {(status && STATUS_TEXT[status]) || SENDING}
        </p>
      )}

      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          void ask();
        }}
      >
        <label htmlFor="chat-question">Your question</label>
        <textarea
          id="chat-question"
          value={question}
          maxLength={MAX_QUESTION}
          rows={3}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void ask();
            }
          }}
        />
        <p className="hint">
          {question.length}/{MAX_QUESTION}. If the research does not cover your question, it may be sent to a web
          search service. Do not include personal details.
        </p>
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !question.trim()}>
            {busy ? "Answering..." : "Ask"}
          </button>
          {exchanges.length > 0 && (
            <button type="button" disabled={busy} onClick={() => setExchanges([])}>
              New conversation
            </button>
          )}
        </div>
      </form>

      {rated && (
        <p className="hint chat-attribution">
          Lean labels: <a href={ALLSIDES_RATINGS_URL}>AllSides Media Bias Ratings</a>.{" "}
          {ALLSIDES_ATTRIBUTION} <a href={ALLSIDES_LICENSE_URL}>License</a>.
        </p>
      )}
    </section>
  );
}

function Answer({ exchange, index }: { exchange: Exchange; index: number }) {
  const anchor = (sourceId: string) => `chat-${index}-${sourceId}`;
  const known = new Set(exchange.sources?.sources.map((s) => s.id) ?? []);
  return (
    <div className="chat-answer" aria-live="polite" aria-busy={!exchange.done}>
      {exchange.answer && (
        <p className="chat-text">
          {answerParts(exchange.answer).map((part, i) =>
            part.kind === "text" ? (
              part.bold ? <strong key={i}>{part.text}</strong> : <Fragment key={i}>{part.text}</Fragment>
            ) : known.has(part.sourceId) ? (
              <a key={i} className="chat-marker" href={`#${anchor(part.sourceId)}`} aria-label={`Source ${part.sourceId}`}>
                [{part.sourceId}]
              </a>
            ) : (
              <span key={i} className="chat-marker">
                [{part.sourceId}]
              </span>
            ),
          )}
        </p>
      )}
      {exchange.error && (
        <p role="alert" className="error">
          {exchange.answer ? `The answer stopped early. ${exchange.error}` : exchange.error}
        </p>
      )}
      {exchange.sources && exchange.sources.sources.length > 0 && (
        <div className="chat-sources">
          <p className="label">Sources</p>
          <ol>
            {exchange.sources.sources.map((source) => {
              const quotes = sourceQuotes(exchange.sources!.citations, source.id);
              const unverified = exchange.sources!.unverified_markers.includes(source.id);
              return (
                <li key={source.id} id={anchor(source.id)}>
                  <p className="chat-source-title">
                    <span className="chat-marker">[{source.id}]</span>{" "}
                    <a href={source.url} target="_blank" rel="noopener noreferrer">
                      {source.title || source.url}
                    </a>
                  </p>
                  <p className="hint">
                    {source.outlet} · {kindLabel(source.kind)} ·{" "}
                    {isRated(source) && source.lean_url ? <a href={source.lean_url}>{leanLabel(source)}</a> : leanLabel(source)}
                    {source.published_at ? ` · ${source.published_at.slice(0, 10)}` : ""}
                    {unverified ? " · Not verified: a cited passage was not found in this source" : ""}
                  </p>
                  {quotes.length > 0 && (
                    <ul className="chat-quotes">
                      {quotes.map((quote, i) => (
                        <li key={i}>
                          <q>{quote.quote}</q>
                          {!quote.verified && <span className="hint"> (not verified)</span>}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </div>
  );
}

/** A cited passage without surrounding space or its own outer quotation marks, since <q> adds them. */
export function cleanQuote(quote: string): string {
  return quote.trim().replace(/^["“”]+|["“”]+$/g, "").trim();
}

/**
 * One source's cited passages, cleaned, each shown once. An answer that cites the same passage twice sends
 * two citations with the same quote (live check 2026-12-02); a repeat is kept as verified if either was.
 */
export function sourceQuotes(citations: ChatCitation[], sourceId: string): { quote: string; verified: boolean }[] {
  const byQuote = new Map<string, { quote: string; verified: boolean }>();
  for (const citation of citations) {
    if (citation.source_id !== sourceId) continue;
    const quote = cleanQuote(citation.quote);
    if (!quote) continue;
    const seen = byQuote.get(quote);
    if (seen) seen.verified ||= citation.verified;
    else byQuote.set(quote, { quote, verified: citation.verified });
  }
  return [...byQuote.values()];
}
