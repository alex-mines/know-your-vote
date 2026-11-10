"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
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
import { columnsToTiers, initTimeline, isComplete, reconcile, type TimelineState } from "@/lib/timeline";
import type { Answer, Profile, ProfileLocation, Stance } from "@/lib/types";

export function ProfilePage() {
  const { profile } = useProfile();
  if (!profile) return null;
  return <ProfileEditor profile={profile} />;
}

const STORAGE_MESSAGE = "Your browser could not save your changes. Free some storage space and try again.";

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

  const shown = shownTopicIds(answers);
  const current = reconcile(timeline, shown);
  const tiers = columnsToTiers(current.columns);
  const topics = computeTopics(answers, tiers);
  const canSave = dirty && isComplete(current);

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

  return (
    <div className="stack">
      <h1>Your profile</h1>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}

      <section className="card" aria-labelledby="summary-heading">
        <h2 id="summary-heading">Summary</h2>
        <SummaryPanel answers={answers} topics={topics} />
      </section>

      <section className="card" aria-labelledby="answers-heading">
        <h2 id="answers-heading">Your answers</h2>
        {TOPICS.map((topic) => (
          <div key={topic.id} className="topic-block">
            <h3>{topic.name}</h3>
            <ul>
              {statementsForTopic(topic.id).map((statement) => (
                <li key={statement.id}>
                  <p>{statement.text}</p>
                  <p>
                    <strong>{stanceText(stanceOf(answers, statement.id))}</strong>{" "}
                    <button
                      type="button"
                      aria-label={`Change answer: ${statement.text}`}
                      onClick={() => setEditing(statement.id)}
                    >
                      Change
                    </button>
                  </p>
                  {editing === statement.id && editingStatement && (
                    <StatementCard
                      key={statement.id}
                      statement={editingStatement}
                      current={stanceOf(answers, statement.id)}
                      onAnswer={(stance) => changeStance(statement.id, stance)}
                      onCancel={() => setEditing(null)}
                    />
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>

      <section className="card" aria-labelledby="order-heading">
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
        {dirty && !isComplete(current) && <p className="hint">Place every issue on the track to save.</p>}
        <div className="row">
          <button type="button" className="primary" disabled={!canSave} onClick={save}>
            Save changes
          </button>
          <button type="button" disabled={!dirty} onClick={discard}>
            Discard changes
          </button>
        </div>
      </section>

      <section className="card" aria-labelledby="location-heading">
        <h2 id="location-heading">Location</h2>
        <p>
          {profile.location.county_name} County. Congressional district {profile.location.districts.congressional}.
          State senate district {profile.location.districts.state_senate}. State house district{" "}
          {profile.location.districts.state_house}.
        </p>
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

      <section className="card" aria-labelledby="actions-heading">
        <h2 id="actions-heading">Actions</h2>
        <div className="row">
          <button type="button" onClick={redo}>
            Redo survey
          </button>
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
      </section>
    </div>
  );
}
