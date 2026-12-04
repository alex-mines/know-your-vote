import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { allConservative, allLiberal, answersFrom } from "@/lib/__tests__/helpers";
import { axisItems } from "@/lib/scoring";
import { ViewsCompass, toX, toY } from "../ViewsCompass";

describe("ViewsCompass", () => {
  it("plots one dot at the fiscal and social scores", () => {
    render(<ViewsCompass answers={allConservative()} />);
    const dot = screen.getByTestId("compass-dot");
    expect(Number(dot.getAttribute("cx"))).toBe(toX(1));
    expect(Number(dot.getAttribute("cy"))).toBe(toY(1));
    expect(screen.queryByTestId("compass-line")).not.toBeInTheDocument();
  });

  it("puts liberal answers at the left and the bottom", () => {
    render(<ViewsCompass answers={allLiberal()} />);
    const dot = screen.getByTestId("compass-dot");
    expect(Number(dot.getAttribute("cx"))).toBeLessThan(toX(0));
    expect(Number(dot.getAttribute("cy"))).toBeGreaterThan(toY(0));
  });

  it("draws a line across the unknown axis when only one axis has answers", () => {
    render(<ViewsCompass answers={answersFrom({ s14: 2 })} />);
    expect(screen.queryByTestId("compass-dot")).not.toBeInTheDocument();
    const line = screen.getByTestId("compass-line");
    expect(line.getAttribute("y1")).toBe(line.getAttribute("y2"));
    expect(Number(line.getAttribute("y1"))).toBe(toY(1));
  });

  it("plots nothing when neither axis has answers", () => {
    render(<ViewsCompass answers={answersFrom({})} />);
    expect(screen.queryByTestId("compass-dot")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compass-line")).not.toBeInTheDocument();
    expect(screen.getByText("No answers to plot")).toBeInTheDocument();
    expect(screen.getAllByText("Not enough answers")).toHaveLength(2);
  });

  it("describes both axes for screen readers and counts the answers used", () => {
    render(<ViewsCompass answers={allLiberal()} />);
    expect(screen.getByRole("img")).toHaveAccessibleName("Fiscal: Strongly liberal. Social: Strongly liberal.");
    const fiscalTotal = axisItems("fiscal").length;
    expect(screen.getByText(`${fiscalTotal} of ${fiscalTotal} answers`)).toBeInTheDocument();
  });

  it("names only the ends of each axis", () => {
    const { container } = render(<ViewsCompass answers={allConservative()} />);
    const labels = [...container.querySelectorAll(".compass-label")].map((l) => l.textContent);
    expect(labels).toEqual(["Socially conservative", "Socially liberal", "Fiscally liberal", "Fiscally conservative"]);
  });
});
