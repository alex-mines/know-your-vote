import { TOPICS } from "@/lib/content";
import { axisSentence, topicLean } from "@/lib/summary";
import type { Answer, AxisId } from "@/lib/types";

const GROUPS: { axis: AxisId; heading: string }[] = [
  { axis: "fiscal", heading: "Fiscal views" },
  { axis: "social", heading: "Social views" },
];

function LeanBar({ topicId, value }: { topicId: string; value: number | null }) {
  if (value === null) {
    return (
      <span className="lean-unsure" data-testid={`lean-${topicId}`}>
        Not sure
      </span>
    );
  }
  const width = `${Math.abs(value) * 50}%`;
  const side = value < 0 ? "liberal" : value > 0 ? "conservative" : "center";
  return (
    <span className="lean-track" data-testid={`lean-${topicId}`} data-side={side}>
      <span className={`lean-fill ${side}`} style={{ width }} />
      <span className="sr-only">
        {side === "center" ? "Your answers were balanced" : `Your answers pointed ${side}`}
      </span>
    </span>
  );
}

export function ViewsBreakdown({ answers }: { answers: Answer[] }) {
  return (
    <div className="breakdown">
      {GROUPS.map(({ axis, heading }) => (
        <section key={axis} className="breakdown-group">
          <div className="breakdown-head">
            <h3>{heading}</h3>
            <span className="breakdown-scale" aria-hidden="true">
              <span>liberal</span>
              <span>conservative</span>
            </span>
          </div>
          <ul>
            {TOPICS.filter((t) => t.axis === axis).map((topic) => (
              <li key={topic.id} className="breakdown-row">
                <span className="breakdown-name">{topic.name}</span>
                <LeanBar topicId={topic.id} value={topicLean(answers, topic.id)} />
              </li>
            ))}
          </ul>
          <p className="hint">{axisSentence(answers, axis)}</p>
        </section>
      ))}
    </div>
  );
}
