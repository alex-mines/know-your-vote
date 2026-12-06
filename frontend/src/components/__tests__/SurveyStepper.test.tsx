import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SurveyStepper } from "../SurveyStepper";

const steps = () => within(screen.getByRole("list", { name: "Survey steps" })).getAllByRole("listitem");

describe("SurveyStepper", () => {
  it("lists the four steps and marks the current one", () => {
    render(<SurveyStepper step="timeline" />);
    expect(steps().map((s) => s.textContent)).toEqual(["Location", "Statements", "Issue order", "Summary"]);
    expect(steps()[2]).toHaveAttribute("aria-current", "step");
    expect(steps().filter((s) => s.hasAttribute("aria-current"))).toHaveLength(1);
  });

  it("marks earlier steps done and later steps to do", () => {
    render(<SurveyStepper step="statements" />);
    expect(steps()[0]).toHaveClass("done");
    expect(steps()[1]).toHaveClass("current");
    expect(steps()[2]).toHaveClass("todo");
    expect(steps()[3]).toHaveClass("todo");
  });

  it("shows how many statements are answered as a progress bar", () => {
    render(<SurveyStepper step="statements" answered={{ done: 9, total: 23 }} />);
    const bar = screen.getByRole("progressbar", { name: "Statements answered" });
    expect(bar).toHaveAttribute("aria-valuenow", "9");
    expect(bar).toHaveAttribute("aria-valuemax", "23");
  });

  it("has no progress bar outside the statements", () => {
    render(<SurveyStepper step="location" />);
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });
});
