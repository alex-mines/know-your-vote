import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { allConservative, allLiberal, answersFrom } from "@/lib/__tests__/helpers";
import { TOPICS } from "@/lib/content";
import { ViewsBreakdown } from "../ViewsBreakdown";

const fill = (topicId: string) => screen.getByTestId(`lean-${topicId}`).querySelector<HTMLElement>(".lean-fill")!;

describe("ViewsBreakdown", () => {
  it("lists every fiscal and social topic under its heading", () => {
    render(<ViewsBreakdown answers={allConservative()} />);
    for (const heading of ["Fiscal views", "Social views"]) {
      expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
    }
    for (const topic of TOPICS.filter((t) => t.axis !== null)) {
      expect(screen.getByTestId(`lean-${topic.id}`)).toBeInTheDocument();
    }
    expect(screen.queryByTestId("lean-elections")).not.toBeInTheDocument();
  });

  it("grows each bar toward the side the answers pointed", () => {
    const { unmount } = render(<ViewsBreakdown answers={allConservative()} />);
    expect(screen.getByTestId("lean-guns")).toHaveAttribute("data-side", "conservative");
    expect(fill("guns").style.width).toBe("50%");
    unmount();
    render(<ViewsBreakdown answers={allLiberal()} />);
    expect(screen.getByTestId("lean-guns")).toHaveAttribute("data-side", "liberal");
    expect(within(screen.getByTestId("lean-guns")).getByText("Your answers pointed liberal")).toBeInTheDocument();
  });

  it("sizes the bar by how strongly the answers pointed", () => {
    render(<ViewsBreakdown answers={answersFrom({ s01: 1 })} />);
    expect(fill("taxes_spending").style.width).toBe("25%");
  });

  it("shows Not sure for a topic with no answers", () => {
    render(<ViewsBreakdown answers={answersFrom({ s01: 1 })} />);
    expect(screen.getByTestId("lean-guns")).toHaveTextContent("Not sure");
  });

  it("keeps the summary sentence for each axis", () => {
    render(<ViewsBreakdown answers={answersFrom({})} />);
    expect(screen.getByText("There were not enough answers to describe your fiscal views.")).toBeInTheDocument();
    expect(screen.getByText("There were not enough answers to describe your social views.")).toBeInTheDocument();
  });
});
