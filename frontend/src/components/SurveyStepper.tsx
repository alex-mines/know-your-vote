import type { SurveyStep } from "@/lib/types";

const STEPS: { id: SurveyStep; label: string }[] = [
  { id: "location", label: "Location" },
  { id: "statements", label: "Statements" },
  { id: "timeline", label: "Issue order" },
  { id: "summary", label: "Summary" },
];

interface Props {
  step: SurveyStep;
  answered?: { done: number; total: number };
}

export function SurveyStepper({ step, answered }: Props) {
  const current = STEPS.findIndex((s) => s.id === step);
  return (
    <div className="survey-progress">
      <ol className="stepper" aria-label="Survey steps">
        {STEPS.map((s, index) => {
          const state = index < current ? "done" : index === current ? "current" : "todo";
          return (
            <li key={s.id} className={`step ${state}`} aria-current={state === "current" ? "step" : undefined}>
              <span className="step-dot" aria-hidden="true" />
              <span className="step-label">{s.label}</span>
            </li>
          );
        })}
      </ol>
      {answered && (
        <div
          className="progress-track"
          role="progressbar"
          aria-label="Statements answered"
          aria-valuemin={0}
          aria-valuemax={answered.total}
          aria-valuenow={answered.done}
        >
          <span className="progress-fill" style={{ width: `${(answered.done / answered.total) * 100}%` }} />
        </div>
      )}
    </div>
  );
}
