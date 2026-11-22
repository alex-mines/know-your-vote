"use client";

import { useState } from "react";
import { AskError, askHelper, type AskTurn } from "@/lib/api";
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
}

export function StatementCard({ statement, current, onAnswer, progress, onBack, onCancel }: Props) {
  const [showExplain, setShowExplain] = useState(false);
  const [showAsk, setShowAsk] = useState(false);
  const [question, setQuestion] = useState("");
  const [thread, setThread] = useState<AskTurn[]>([]);
  const [reply, setReply] = useState<{ question: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
    <section className="card" aria-labelledby={`statement-${statement.id}`}>
      {progress && <p className="progress">{progress}</p>}
      <h2 id={`statement-${statement.id}`}>{statement.text}</h2>
      <div className="stances" role="group" aria-label="Your answer">
        {STANCES.map((stance) => (
          <button
            key={stance.value}
            type="button"
            aria-pressed={current === stance.value}
            className={current === stance.value ? "selected" : ""}
            onClick={() => onAnswer(stance.value)}
          >
            {stance.label}
          </button>
        ))}
      </div>
      <div className="row helpers">
        <button type="button" aria-expanded={showExplain} onClick={() => setShowExplain((v) => !v)}>
          Explain this question
        </button>
        <button type="button" aria-expanded={showAsk} onClick={() => setShowAsk((v) => !v)}>
          Ask a question
        </button>
        <button type="button" aria-pressed={current === null} onClick={() => onAnswer(null)}>
          Not sure
        </button>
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

      {(onBack || onCancel) && (
        <div className="row">
          {onBack && (
            <button type="button" onClick={onBack}>
              Back
            </button>
          )}
          {onCancel && (
            <button type="button" onClick={onCancel}>
              Cancel
            </button>
          )}
        </div>
      )}
    </section>
  );
}
