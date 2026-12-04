"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AddressForm } from "./AddressForm";
import { StatementCard } from "./StatementCard";
import { SummaryPanel } from "./SummaryPanel";
import { Timeline } from "./Timeline";
import { districtsChanged } from "@/lib/api";
import { STATEMENTS, TOPICS, statementsForTopic } from "@/lib/content";
import { StorageUnavailableError, clearAll, clearDraft, saveProfile, useProfile } from "@/lib/profileStore";
import { WELCOME_ROUTE } from "@/lib/routing";
import { buildProfile, computeTopics, shownTopicIds, stanceOf } from "@/lib/scoring";
import { STANCES } from "./StatementCard";
import { columnsToTiers, initTimeline, reconcile, type TimelineState } from "@/lib/timeline";
import type { Answer, Profile, ProfileLocation, Stance } from "@/lib/types";

export function ProfilePage() {
  const { profile } = useProfile();
  if (!profile) return null;
  return <ProfileEditor profile={profile} />;
}

const STORAGE_MESSAGE = "Your browser could not save your changes. Free some storage space and try again.";
const SAVED_MESSAGE_MS = 4000;

const SECTIONS = [
  ["summary", "Summary"],
  ["answers", "Your answers"],
  ["order", "Issue order"],
  ["location", "Location"],
  ["actions", "Actions"],
] as const;

type SectionId = (typeof SECTIONS)[number][0];

const savedDate = new Intl.DateTimeFormat("en-US", { dateStyle: "medium" });

function useCurrentSection(): SectionId {
  const [current, setCurrent] = useState<SectionId>("summary");
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.find((entry) => entry.isIntersecting);
        if (visible) setCurrent(visible.target.id as SectionId);
      },
      { rootMargin: "-40% 0px -55% 0px" },
    );
    for (const [id] of SECTIONS) {
      const element = document.getElementById(id);
      if (element) observer.observe(element);
    }
    return () => observer.disconnect();
  }, []);
  return current;
}

function stanceText(stance: Stance | null | undefined): string {
  if (stance === null || stance === undefined) return "Not sure";
  return STANCES.find((s) => s.value === stance)!.label;
}

function ProfileEditor({ profile }: { profile: Profile }) {
  const router = useRouter();
  const [answers, setAnswers] = useState<Answer[]>(profile.answers);
  const [timeline, setTimeline] = useState<TimelineState>(() =>
    initTimeline(
      shownTopicIds(profile.answers),
      Object.fromEntries(profile.topics.flatMap((t) => (t.tier === null ? [] : [[t.topic_id, t.tier]]))),
    ),
  );
  const [dirty, setDirty] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [changingAddress, setChangingAddress] = useState(false);
  const [pendingLocation, setPendingLocation] = useState<ProfileLocation | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openTopics, setOpenTopics] = useState<Set<string>>(() => new Set());
  const currentSection = useCurrentSection();

  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(null), SAVED_MESSAGE_MS);
    return () => clearTimeout(timer);
  }, [message]);

  function toggleTopic(topicId: string, open: boolean) {
    setOpenTopics((previous) => {
      if (previous.has(topicId) === open) return previous;
      const next = new Set(previous);
      if (open) next.add(topicId);
      else next.delete(topicId);
      return next;
    });
  }

  const shown = shownTopicIds(answers);
  const current = reconcile(timeline, shown);
  const tiers = columnsToTiers(current.columns);
  const topics = computeTopics(answers, tiers);

  function guarded(action: () => void) {
    try {
      action();
      setError(null);
    } catch (caught) {
      if (caught instanceof StorageUnavailableError) setError(STORAGE_MESSAGE);
    }
  }

  function changeStance(statementId: string, stance: Stance | null) {
    const next = [...answers.filter((a) => a.statement_id !== statementId), { statement_id: statementId, stance }];
    setAnswers(next);
    setTimeline(reconcile(timeline, shownTopicIds(next)));
    setDirty(true);
    setEditing(null);
    setMessage(null);
  }

  function save() {
    guarded(() => {
      saveProfile(buildProfile({ answers, context: profile.context, tiers, location: profile.location }));
      setDirty(false);
      setMessage("Your changes are saved.");
    });
  }

  function discard() {
    setAnswers(profile.answers);
    setTimeline(
      initTimeline(
        shownTopicIds(profile.answers),
        Object.fromEntries(profile.topics.flatMap((t) => (t.tier === null ? [] : [[t.topic_id, t.tier]]))),
      ),
    );
    setDirty(false);
    setMessage(null);
  }

  function applyLocation(location: ProfileLocation) {
    guarded(() => {
      const stored = Object.fromEntries(profile.topics.flatMap((t) => (t.tier === null ? [] : [[t.topic_id, t.tier]])));
      saveProfile(buildProfile({ answers: profile.answers, context: profile.context, tiers: stored, location }));
      setPendingLocation(null);
      setChangingAddress(false);
    });
  }

  function onAddress(location: ProfileLocation) {
    if (districtsChanged(profile.location, location)) setPendingLocation(location);
    else applyLocation(location);
  }

  function redo() {
    clearDraft();
    router.push(WELCOME_ROUTE);
  }

  function wipe() {
    clearAll();
    router.push(WELCOME_ROUTE);
  }

  const editingStatement = STATEMENTS.find((s) => s.id === editing);

  const { county_name, districts } = profile.location;

  return (
    <div className="stack profile">
      <header className="profile-header">
        <h1>Your profile</h1>
        <p className="profile-meta">
          {county_name} County · Congressional {districts.congressional} · Senate {districts.state_senate} · House{" "}
          {districts.state_house}
        </p>
        <p className="hint">Last saved {savedDate.format(new Date(profile.updated_at))}</p>
      </header>

      <nav className="section-nav" aria-label="Profile sections">
        <ul>
          {SECTIONS.map(([id, label]) => (
            <li key={id}>
              <a href={`#${id}`} aria-current={currentSection === id ? "true" : undefined}>
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      <section id="summary" className="card" aria-labelledby="summary-heading">
        <h2 id="summary-heading">Summary</h2>
        <SummaryPanel answers={answers} topics={topics} />
      </section>

      <section id="answers" className="card" aria-labelledby="answers-heading">
        <h2 id="answers-heading">Your answers</h2>
        <div className="topic-groups">
          {TOPICS.map((topic) => {
            const statements = statementsForTopic(topic.id);
            const answered = statements.filter((s) => stanceOf(answers, s.id) !== null).length;
            return (
              <details
                key={topic.id}
                className="topic-group"
                open={openTopics.has(topic.id)}
                onToggle={(event) => toggleTopic(topic.id, event.currentTarget.open)}
              >
                <summary>
                  <h3>{topic.name}</h3>
                  <span className="topic-count">
                    {answered} of {statements.length} answered
                  </span>
                </summary>
                <ul>
                  {statements.map((statement) => {
                    const stance = stanceOf(answers, statement.id);
                    return (
                      <li key={statement.id} className="answer-row">
                        <p className="answer-text">{statement.text}</p>
                        <div className="answer-meta">
                          <span className={`pill${stance === null ? " muted" : ""}`}>{stanceText(stance)}</span>
                          <button
                            type="button"
                            aria-label={`Change answer: ${statement.text}`}
                            onClick={() => setEditing(statement.id)}
                          >
                            Change
                          </button>
                        </div>
                        {editing === statement.id && editingStatement && (
                          <StatementCard
                            key={statement.id}
                            statement={editingStatement}
                            current={stance}
                            onAnswer={(next) => changeStance(statement.id, next)}
                            onCancel={() => setEditing(null)}
                          />
                        )}
                      </li>
                    );
                  })}
                </ul>
              </details>
            );
          })}
        </div>
      </section>

      <section id="order" className="card" aria-labelledby="order-heading">
        <h2 id="order-heading">Issue order</h2>
        {shown.length === 0 ? (
          <p>You marked every topic as not sure, so there is nothing to order.</p>
        ) : (
          <Timeline
            state={current}
            onChange={(next) => {
              setTimeline(next);
              setDirty(true);
              setMessage(null);
            }}
          />
        )}
      </section>

      <section id="location" className="card" aria-labelledby="location-heading">
        <h2 id="location-heading">Location</h2>
        <dl className="district-list">
          <div>
            <dt>County</dt>
            <dd>{county_name}</dd>
          </div>
          <div>
            <dt>Congressional district</dt>
            <dd>{districts.congressional}</dd>
          </div>
          <div>
            <dt>State senate district</dt>
            <dd>{districts.state_senate}</dd>
          </div>
          <div>
            <dt>State house district</dt>
            <dd>{districts.state_house}</dd>
          </div>
        </dl>
        {!changingAddress && (
          <button type="button" onClick={() => setChangingAddress(true)}>
            Change address
          </button>
        )}
        {changingAddress && !pendingLocation && (
          <>
            <AddressForm onResolved={onAddress} submitLabel="Look up address" />
            <button type="button" onClick={() => setChangingAddress(false)}>
              Cancel
            </button>
          </>
        )}
        {pendingLocation && (
          <div className="panel" role="alertdialog" aria-label="Confirm new location">
            <p>
              New location: {pendingLocation.county_name} County, congressional district{" "}
              {pendingLocation.districts.congressional}.
            </p>
            <p>Your ballot may change. Saved ballot items that no longer apply will be removed.</p>
            <div className="row">
              <button type="button" className="primary" onClick={() => applyLocation(pendingLocation)}>
                Confirm new location
              </button>
              <button
                type="button"
                onClick={() => {
                  setPendingLocation(null);
                  setChangingAddress(false);
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>

      <section id="actions" className="card" aria-labelledby="actions-heading">
        <h2 id="actions-heading">Actions</h2>
        <div className="action-row">
          <div>
            <p className="label">Redo the survey</p>
            <p className="hint">Go through every statement again from the start.</p>
          </div>
          <button type="button" onClick={redo}>
            Redo survey
          </button>
        </div>
        <div className="danger-zone">
          <div className="action-row">
            <div>
              <p className="label">Remove your data</p>
              <p className="hint">Delete your profile and survey progress from this browser.</p>
            </div>
            <button type="button" className="danger" onClick={() => setConfirmClear(true)}>
              Clear all my data
            </button>
          </div>
          {confirmClear && (
            <div className="panel" role="alertdialog" aria-label="Confirm clearing data">
              <p>This removes your profile and survey progress from this browser. You cannot undo it.</p>
              <div className="row">
                <button type="button" className="danger" onClick={wipe}>
                  Yes, clear my data
                </button>
                <button type="button" onClick={() => setConfirmClear(false)}>
                  Keep my data
                </button>
              </div>
            </div>
          )}
        </div>
      </section>

      {dirty && (
        <div className="save-bar" data-testid="save-bar">
          <p className="save-bar-text">You have unsaved changes.</p>
          <div className="row">
            <button type="button" onClick={discard}>
              Discard changes
            </button>
            <button type="button" className="primary" onClick={save}>
              Save changes
            </button>
          </div>
        </div>
      )}
      {!dirty && message && (
        <div className="save-bar saved" data-testid="save-bar" aria-hidden="true">
          <p className="save-bar-text">{message}</p>
        </div>
      )}
      <p className="sr-only" role="status">
        {message}
      </p>
    </div>
  );
}
