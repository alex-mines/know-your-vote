import { LABEL_MIXED_BELOW, LABEL_STRONG_FROM, axisItems, computeAxis } from "@/lib/scoring";
import type { Answer, AxisId, ProfileAxis } from "@/lib/types";

const SIZE = 240;
const CENTER = SIZE / 2;
const REACH = 104;

export const toX = (score: number) => CENTER + score * REACH;
export const toY = (score: number) => CENTER - score * REACH;

function answeredCount(axis: AxisId, result: ProfileAxis): string {
  const total = axisItems(axis).length;
  return `${Math.round(result.confidence * total)} of ${total}`;
}

export function ViewsCompass({ answers }: { answers: Answer[] }) {
  const fiscal = computeAxis(answers, "fiscal");
  const social = computeAxis(answers, "social");
  const mixedLow = toX(-LABEL_MIXED_BELOW);
  const mixedWidth = toX(LABEL_MIXED_BELOW) - mixedLow;
  const edgeLow = CENTER - REACH;
  const edgeHigh = CENTER + REACH;
  const strong = [-LABEL_STRONG_FROM, LABEL_STRONG_FROM];

  return (
    <figure className="compass">
      <svg
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        role="img"
        aria-label={`Fiscal: ${fiscal.label}. Social: ${social.label}.`}
        data-testid="compass"
      >
        <rect className="compass-frame" x={edgeLow} y={edgeLow} width={REACH * 2} height={REACH * 2} rx={6} />
        <rect className="compass-band" x={mixedLow} y={edgeLow} width={mixedWidth} height={REACH * 2} />
        <rect className="compass-band" x={edgeLow} y={mixedLow} width={REACH * 2} height={mixedWidth} />
        {strong.map((s) => (
          <g key={s} className="compass-strong">
            <line x1={toX(s)} x2={toX(s)} y1={edgeLow} y2={edgeHigh} />
            <line x1={edgeLow} x2={edgeHigh} y1={toY(s)} y2={toY(s)} />
          </g>
        ))}
        <line className="compass-axis" x1={edgeLow} x2={edgeHigh} y1={CENTER} y2={CENTER} />
        <line className="compass-axis" x1={CENTER} x2={CENTER} y1={edgeLow} y2={edgeHigh} />
        <text className="compass-label" x={CENTER} y={edgeLow - 6} textAnchor="middle">
          Socially conservative
        </text>
        <text className="compass-label" x={CENTER} y={edgeHigh + 14} textAnchor="middle">
          Socially liberal
        </text>
        <text className="compass-label" x={edgeLow + 4} y={CENTER - 6}>
          Fiscally liberal
        </text>
        <text className="compass-label" x={edgeHigh - 4} y={CENTER - 6} textAnchor="end">
          Fiscally conservative
        </text>
        {fiscal.score !== null && social.score !== null && (
          <circle className="compass-dot" data-testid="compass-dot" cx={toX(fiscal.score)} cy={toY(social.score)} r={7} />
        )}
        {fiscal.score !== null && social.score === null && (
          <line
            className="compass-guess"
            data-testid="compass-line"
            x1={toX(fiscal.score)}
            x2={toX(fiscal.score)}
            y1={edgeLow}
            y2={edgeHigh}
          />
        )}
        {fiscal.score === null && social.score !== null && (
          <line
            className="compass-guess"
            data-testid="compass-line"
            x1={edgeLow}
            x2={edgeHigh}
            y1={toY(social.score)}
            y2={toY(social.score)}
          />
        )}
        {fiscal.score === null && social.score === null && (
          <text className="compass-empty" x={CENTER} y={CENTER + 26} textAnchor="middle">
            No answers to plot
          </text>
        )}
      </svg>
      <figcaption className="compass-caption">
        {(
          [
            ["fiscal", "Fiscal", fiscal],
            ["social", "Social", social],
          ] as const
        ).map(([axis, name, result]) => (
          <span key={axis} className="chip axis-chip">
            <span className="chip-key">{name}</span>
            <span>{result.label}</span>
            <span className="chip-note">{answeredCount(axis, result)} answers</span>
          </span>
        ))}
      </figcaption>
    </figure>
  );
}
