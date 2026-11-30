import { GROUPS } from "@/lib/contests";
import type { ContestGroupId } from "@/lib/types";

export type FilterValue = ContestGroupId | "all";

const OPTIONS: { id: FilterValue; label: string }[] = [{ id: "all", label: "All" }, ...GROUPS];

// BALLOTVIEW_SPEC.md section 8.7: toggle buttons, one active at a time. The choice is not stored.
export function BallotFilter({ value, onChange }: { value: FilterValue; onChange: (value: FilterValue) => void }) {
  return (
    <div className="row" role="group" aria-label="Filter ballot items">
      {OPTIONS.map((option) => (
        <button key={option.id} type="button" aria-pressed={value === option.id} onClick={() => onChange(option.id)}>
          {option.label}
        </button>
      ))}
    </div>
  );
}
