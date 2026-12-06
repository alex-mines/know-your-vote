"use client";

import { useEffect, useRef, useState } from "react";
import { AskError, askHelper, type AskTurn } from "@/lib/api";
import { topicById } from "@/lib/content";
import type { Statement, Stance } from "@/lib/types";

export const STANCES: { value: Stance; label: string }[] = [
  { value: -2, label: "Strongly disagree" },
  { value: -1, label: "Disagree" },
  { value: 0, label: "Neutral" },
  { value: 1, label: "Agree" },
  { value: 2, label: "Strongly agree" },
];

export const MAX_QUESTION = 300;
export const MAX_THREAD = 4;

interface Props {
  statement: Statement;
  current: Stance | null | undefined;
  onAnswer: (stance: Stance | null) => void;
  progress?: string;
  onBack?: () => void;
  onCancel?: () => void;
  shortcuts?: boolean;
}

function typingInField(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

function useNumberKeys(enabled: boolean, onAnswer: (stance: Stance) => void) {
  const latest = useRef(onAnswer);
  latest.current = onAnswer;
  useEffect(() => {
    if (!enabled) return;
    function onKey(event: KeyboardEvent) {
      if (event.repeat || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      if (typingInField(event.target) || !/^[1-5]$/.test(event.key)) return;
      event.preventDefault();
      latest.current(STANCES[Number(event.key) - 1].value);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled]);
}

export function StatementCard({ statement, current, onAnswer, progress, onBack, onCancel, shortcuts = false }: Props) {
  const [showExplain, setShowExplain] = useState(false);
  const [showAsk, setShowAsk] = useState(false);
  const [question, setQuestion] = useState("");
  const [thread, setThread] = useState<AskTurn[]>([]);
  const [reply, setReply] = useState<{ question: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useNumberKeys(shortcuts, onAnswer);

  async function ask() {
    const text = question.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    setReply({ question: text, text: "" });
    try {
      const full = await askHelper(
        { statementId: statement.id, question: text, thread },
        (partial) => setReply({ question: text, text: partial }),
      );
      setThread((prev) => {
        const turns: AskTurn[] = [...prev, { role: "user", text }, { role: "assistant", text: full }];
        return turns.slice(-MAX_THREAD);
      });
      setQuestion("");
    } catch (caught) {
      setReply(null);
      setError(caught instanceof AskError ? caught.message : "The question helper is not available right now.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card statement-card" aria-labelledby={`statement-${statement.id}`}>
      <div className="statement-top">
        {onBack && (
          <button type="button" className="link-button back-link" onClick={onBack}>
            Back
          </button>
        )}
        <span className="chip topic-chip">{topicById(statement.topic_id).name}</span>
        {progress && <p className="progress">{progress}</p>}
      </div>
      <h2 id={`statement-${statement.id}`} className="statement-text">
        {statement.text}
      </h2>
      <div className="scale" role="group" aria-label="Your answer">
        {STANCES.map((stance, index) => (
          <button
            key={stance.value}
            type="button"
            aria-pressed={current === stance.value}
            className={`scale-option weight-${Math.abs(stance.value)}${current === stance.value ? " selected" : ""}`}
            onClick={() => onAnswer(stance.value)}
          >
            <span className="scale-dot" aria-hidden="true" />
            <span className="scale-label">{stance.label}</span>
            {shortcuts && (
              <kbd className="scale-key" aria-hidden="true">
                {index + 1}
              </kbd>
            )}
          </button>
        ))}
      </div>
      {shortcuts && <p className="hint scale-hint">Tip: press 1 to 5 on your keyboard to answer.</p>}
      <div className="statement-actions">
        <button
          type="button"
          className={`not-sure${current === null ? " selected" : ""}`}
          aria-pressed={current === null}
          onClick={() => onAnswer(null)}
        >
          Not sure
        </button>
        <div className="helper-links">
          <button
            type="button"
            className="link-button"
            aria-expanded={showExplain}
            onClick={() => setShowExplain((v) => !v)}
          >
            Explain this question
          </button>
          <button type="button" className="link-button" aria-expanded={showAsk} onClick={() => setShowAsk((v) => !v)}>
            Ask a question
          </button>
        </div>
      </div>

      {showExplain && (
        <div className="panel" data-testid="explain-panel">
          <p>{statement.plain_text}</p>
          <p>{statement.meaning_note}</p>
        </div>
      )}

      {showAsk && (
        <form
          className="panel stack"
          onSubmit={(event) => {
            event.preventDefault();
            void ask();
          }}
        >
          <label htmlFor={`ask-${statement.id}`}>Your question about this statement</label>
          <textarea
            id={`ask-${statement.id}`}
            value={question}
            maxLength={MAX_QUESTION}
            rows={2}
            onChange={(event) => setQuestion(event.target.value)}
          />
          <p className="hint">
            {question.length}/{MAX_QUESTION}. The helper explains the statement. It does not tell you what to pick.
          </p>
          <button type="submit" disabled={busy || !question.trim()}>
            {busy ? "Thinking..." : "Ask"}
          </button>
          {reply && (
            <div aria-live="polite" data-testid="helper-reply">
              <p className="hint">You asked: {reply.question}</p>
              <p>{reply.text}</p>
            </div>
          )}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </form>
      )}

      {onCancel && (
        <div className="row">
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        </div>
      )}
    </section>
  );
}
