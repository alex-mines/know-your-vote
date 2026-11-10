import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { allConservative, answersFrom } from "@/lib/__tests__/helpers";
import { computeTopics } from "@/lib/scoring";
import { SummaryPanel } from "../SummaryPanel";

describe("SummaryPanel", () => {
  it("always shows the not-a-recommendation line", () => {
    const answers = allConservative();
    render(<SummaryPanel answers={answers} topics={computeTopics(answers, {})} />);
    expect(screen.getByText("This summary describes your answers. It is not a voting recommendation.")).toBeInTheDocument();
  });

  it("shows axis labels, tied top issues side by side and the not sure list", () => {
    const answers = answersFrom({ s14: 1, s15: 1, s10: 1, s11: 1 });
    const topics = computeTopics(answers, { guns: 1, abortion: 1 });
    render(<SummaryPanel answers={answers} topics={topics} />);
    const summary = within(screen.getByTestId("summary"));
    expect(summary.getByText("Abortion access and Gun policy")).toBeInTheDocument();
    expect(summary.getByText(/Taxes and state spending/)).toBeInTheDocument();
    expect(summary.getByText("Not enough answers")).toBeInTheDocument();
  });
});
