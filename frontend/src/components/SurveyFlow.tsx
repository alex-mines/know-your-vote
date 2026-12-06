"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AddressForm } from "./AddressForm";
import { ContextCard } from "./ContextCard";
import { StatementCard } from "./StatementCard";
import { SummaryPanel } from "./SummaryPanel";
import { SurveyStepper } from "./SurveyStepper";
import { Timeline } from "./Timeline";
import {
  StorageUnavailableError, clearDraft, getDraft, getProfile, getProfileStatus, saveDraft, saveProfile,
} from "@/lib/profileStore";
import { BALLOT_ROUTE, PROFILE_ROUTE } from "@/lib/routing";
import { buildProfile, computeTopics, shownTopicIds, stanceOf } from "@/lib/scoring";
import {
  TOTAL_ITEMS, answerContext, answerStatement, answeredCount, continueFromTimeline, currentItem, editAnswers,
  goBack, newDraft, setLocation, setTiers,
} from "@/lib/surveyFlow";
import { columnsToTiers, initTimeline, reconcile, type TimelineState } from "@/lib/timeline";
import type { ProfileLocation, ProfileStatus, SurveyDraft } from "@/lib/types";

const STORAGE_MESSAGE = "Your browser could not save your answers. Free some storage space and try again.";

export function SurveyFlow() {
  const router = useRouter();
  const [draft, setDraft] = useState<SurveyDraft | null>(null);
  const [status, setStatus] = useState<ProfileStatus>("none");
  const [redo, setRedo] = useState(false);
  const [storageError, setStorageError] = useState<string | null>(null);

  useEffect(() => {
    const saved = getDraft();
    const profile = getProfile();
    setStatus(getProfileStatus());
    setRedo(profile !== null);
    setDraft(saved ?? newDraft(profile?.location ?? null));
  }, []);

  function update(next: SurveyDraft) {
    try {
      saveDraft(next);
      setStorageError(null);
    } catch (error) {
      if (error instanceof StorageUnavailableError) setStorageError(STORAGE_MESSAGE);
    }
    setDraft(next);
  }

  const shown = useMemo(() => (draft ? shownTopicIds(draft.answers) : []), [draft]);

  if (!draft) return <p>Loading...</p>;

  function cancelRedo() {
    clearDraft();
    router.push(PROFILE_ROUTE);
  }

  function confirm(current: SurveyDraft) {
    if (!current.location) return;
    try {
      saveProfile(
        buildProfile({
          answers: current.answers,
          context: current.context,
          tiers: current.tiers,
          location: current.location,
        }),
      );
      clearDraft();
      router.push(BALLOT_ROUTE);
    } catch (error) {
      if (error instanceof StorageUnavailableError) setStorageError(STORAGE_MESSAGE);
    }
  }

  const header = (
    <>
      {status === "outdated" && (
        <p role="alert" className="notice">
          Your saved profile is outdated. Take the survey again to continue.
        </p>
      )}
      {storageError && (
        <p role="alert" className="error">
          {storageError}
        </p>
      )}
      {redo && (
        <p>
          <button type="button" className="link-button" onClick={cancelRedo}>
            Cancel and keep my current profile
          </button>
        </p>
      )}
      <SurveyStepper
        step={draft.step}
        answered={draft.step === "statements" ? { done: answeredCount(draft), total: TOTAL_ITEMS } : undefined}
      />
    </>
  );

  if (draft.step === "location") {
    return (
      <div className="stack survey">
        {header}
        <div className="welcome">
          <div className="welcome-intro">
            <h1>Welcome</h1>
            <p className="lede">Tell us where you vote and answer a few statements. This takes about five minutes.</p>
            <ol className="welcome-steps">
              <li>
                <strong>Where you vote</strong>
                <span>Your address finds your districts. We do not save it.</span>
              </li>
              <li>
                <strong>{TOTAL_ITEMS} short questions</strong>
                <span>Agree, disagree or skip. There are no right answers.</span>
              </li>
              <li>
                <strong>What matters most</strong>
                <span>Put the issues in order, if you like.</span>
              </li>
              <li>
                <strong>Your summary</strong>
                <span>Check it, then see your ballot.</span>
              </li>
            </ol>
          </div>
          <div className="card welcome-card">
            <h2>Where do you vote?</h2>
            {draft.location && (
              <div className="panel">
                <p>
                  Current location: {draft.location.county_name} County, congressional district{" "}
                  {draft.location.districts.congressional}.
                </p>
                <button type="button" onClick={() => update(setLocation(draft, draft.location as ProfileLocation))}>
                  Keep this location
                </button>
              </div>
            )}
            <AddressForm onResolved={(location) => update(setLocation(draft, location))} />
          </div>
        </div>
      </div>
    );
  }

  if (draft.step === "statements") {
    const item = currentItem(draft);
    const progress = `${draft.index + 1} of ${TOTAL_ITEMS}`;
    return (
      <div className="stack survey">
        {header}
        {item?.kind === "statement" && (
          <StatementCard
            key={item.statement.id}
            statement={item.statement}
            current={stanceOf(draft.answers, item.statement.id)}
            progress={progress}
            shortcuts
            onBack={() => update(goBack(draft))}
            onAnswer={(stance) => update(answerStatement(draft, item.statement.id, stance))}
          />
        )}
        {item?.kind === "context" && (
          <ContextCard
            key={item.item.id}
            item={item.item}
            current={draft.context[item.item.field]}
            progress={progress}
            onBack={() => update(goBack(draft))}
            onAnswer={(value) => update(answerContext(draft, item.item.field, value))}
          />
        )}
      </div>
    );
  }

  if (draft.step === "timeline") {
    return (
      <TimelineStep
        draft={draft}
        shown={shown}
        header={header}
        onTiers={(tiers) => update(setTiers(draft, tiers))}
        onBack={() => update(goBack(draft))}
        onContinue={() => update(continueFromTimeline(draft))}
      />
    );
  }

  const topics = computeTopics(draft.answers, draft.tiers);
  return (
    <div className="stack survey">
      {header}
      <h1>Your summary</h1>
      <p className="lede">Check that this sounds like you. You can change any answer later on your profile.</p>
      <SummaryPanel answers={draft.answers} topics={topics} />
      <div className="row survey-actions">
        <button type="button" className="primary" onClick={() => confirm(draft)}>
          Looks right, save
        </button>
        <button type="button" onClick={() => update(editAnswers(draft))}>
          Edit my answers
        </button>
      </div>
    </div>
  );
}

interface TimelineStepProps {
  draft: SurveyDraft;
  shown: string[];
  header: React.ReactNode;
  onTiers: (tiers: Record<string, number>) => void;
  onBack: () => void;
  onContinue: () => void;
}

function TimelineStep({ draft, shown, header, onTiers, onBack, onContinue }: TimelineStepProps) {
  const [state, setState] = useState<TimelineState>(() => initTimeline(shown, draft.tiers));
  const current = reconcile(state, shown);

  function change(next: TimelineState) {
    setState(next);
    onTiers(columnsToTiers(next.columns));
  }

  return (
    <div className="stack survey">
      {header}
      <h1>What matters most to you?</h1>
      <p>Drag the issues in order from most important to least important. Drop issues in the same row when they matter equally. Leave an issue in Not placed yet if you are not sure how important it is.</p>
      <Timeline state={current} onChange={change} />
      <div className="row survey-actions">
        <button type="button" onClick={onBack}>
          Back
        </button>
        <button type="button" className="primary" onClick={onContinue}>
          Continue
        </button>
      </div>
    </div>
  );
}
