import { act, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CompareError, compare } from "@/lib/api";
import { LOCATION } from "@/lib/__tests__/helpers";
import { STATEMENTS, TOPICS } from "@/lib/content";
import { saveProfile } from "@/lib/profileStore";
import { buildProfile } from "@/lib/scoring";
import type { ComparisonOk, Profile, Stance } from "@/lib/types";
import { ComparisonPanel, DISCLAIMER, tallyLine } from "../ComparisonPanel";
import amendment87 from "./fixtures/compare-amendment-87.json";
import proposition134 from "./fixtures/compare-proposition-134.json";

vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), compare: vi.fn() }));
const compareMock = vi.mocked(compare);

const CONTEST = "co-2026-amendment-87";
const topicName = (id: string) => TOPICS.find((t) => t.id === id)!.name;
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const A87 = () => copy(amendment87) as ComparisonOk;
const P134 = () => copy(proposition134) as ComparisonOk;

function seed(stance: Stance = 1): Profile {
  const answers = STATEMENTS.map((s) => ({ statement_id: s.id, stance: s.topic_id === "guns" ? null : stance }));
  const profile = buildProfile({ answers, context: { first_time_colorado_voter: false }, tiers: { taxes_spending: 1, abortion: 2 }, location: LOCATION });
  saveProfile(profile);
  return profile;
}

async function renderWith(result: unknown) {
  seed();
  compareMock.mockResolvedValue(result as ComparisonOk);
  render(<ComparisonPanel contestId={CONTEST} />);
  await waitFor(() => expect(compareMock).toHaveBeenCalled());
}

beforeEach(() => {
  compareMock.mockReset();
});

describe("ComparisonPanel: statuses", () => {
  it("asks for the survey without calling the backend when there is no profile", () => {
    render(<ComparisonPanel contestId={CONTEST} />);
    expect(screen.getByRole("heading", { name: "How this fits you" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Take the survey" })).toHaveAttribute("href", "/welcome");
    expect(compareMock).not.toHaveBeenCalled();
  });

  it("sends the stored profile and the contest ID", async () => {
    const profile = seed();
    compareMock.mockResolvedValue({ status: "needs_research", contest_id: CONTEST });
    render(<ComparisonPanel contestId={CONTEST} />);
    await waitFor(() => expect(compareMock).toHaveBeenCalledWith(CONTEST, profile));
  });

  it("shows the collecting sources state for needs_research", async () => {
    await renderWith({ status: "needs_research", contest_id: CONTEST });
    expect(await screen.findByText(/still collecting sources/)).toBeInTheDocument();
  });

  it("shows the survey link for needs_profile", async () => {
    await renderWith({ status: "needs_profile", contest_id: CONTEST });
    expect(await screen.findByRole("link", { name: "Take the survey" })).toBeInTheDocument();
  });

  it("shows a plain message on an error", async () => {
    seed();
    compareMock.mockRejectedValue(new CompareError("RATE_LIMITED"));
    render(<ComparisonPanel contestId={CONTEST} />);
    expect(await screen.findByText("Too many requests. Try again in a few minutes.")).toBeInTheDocument();
  });

  it("compares again when the profile changes", async () => {
    seed(1);
    compareMock.mockResolvedValue({ status: "needs_research", contest_id: CONTEST });
    render(<ComparisonPanel contestId={CONTEST} />);
    await waitFor(() => expect(compareMock).toHaveBeenCalledTimes(1));
    act(() => {
      seed(-1);
    });
    await waitFor(() => expect(compareMock).toHaveBeenCalledTimes(2));
    expect(compareMock.mock.calls[1][1].profile_hash).not.toBe(compareMock.mock.calls[0][1].profile_hash);
  });
});

describe("ComparisonPanel: a measure (real Amendment 87 output)", () => {
  it("states the counts first, with no score or verdict", async () => {
    await renderWith(A87());
    expect(await screen.findByTestId("tally")).toHaveTextContent(
      "3 of 5 topics could be compared: 2 match, 1 differs. 1 topic is unclear.",
    );
    expect(screen.getByTestId("tally")).not.toHaveTextContent("%");
    const panel = screen.getByTestId("comparison-panel");
    expect(panel.textContent).not.toMatch(/you should vote|leans yes|leans no|strong alignment|best match|score/i);
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();
    expect(screen.getByTestId("narrative")).toHaveTextContent(/The final decision is yours\.$/);
  });

  it("lists issues in the given order with badges, and importance not stated last", async () => {
    await renderWith(A87());
    await screen.findByTestId("tally");
    expect(screen.getAllByTestId("badge").map((b) => b.textContent)).toEqual(["Differs", "Matches", "Matches", "Unclear"]);
    const unstated = screen.getByRole("heading", { name: "Importance not stated" }).parentElement!;
    expect(within(unstated).getByText(topicName("business_labor"))).toBeInTheDocument();
  });

  it("shows citations as new-tab links with the exact quote and lean", async () => {
    const result = A87();
    await renderWith(result);
    await screen.findByTestId("tally");
    const source = result.sources.find((s) => s.lean === "lean_left")!;
    const links = screen.getAllByRole("link", { name: source.title });
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(link).toHaveAttribute("href", source.url);
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
    const quote = result.claims.find((c) => c.id === "c4")!.citations[0].quote;
    expect(screen.getAllByText(quote).length).toBeGreaterThan(0);
    expect(screen.getAllByText(`${source.outlet}, Lean left`).length).toBeGreaterThan(0);
    const unrated = result.sources.find((s) => s.lean === "unrated" && screen.queryAllByRole("link", { name: s.title }).length > 0)!;
    for (const link of screen.getAllByRole("link", { name: unrated.title })) {
      expect(link.parentElement).toHaveTextContent(`${unrated.outlet}, Not rated`);
      expect(link.parentElement).not.toHaveTextContent("Center");
    }
  });

  it("shows the AllSides attribution when a lean is shown, and not otherwise", async () => {
    await renderWith(A87());
    const attribution = await screen.findByTestId("allsides-attribution");
    expect(attribution).toHaveTextContent("AllSides Media Bias Ratings by AllSides.com");
    expect(within(attribution).getByRole("link", { name: "License" })).toHaveAttribute("target", "_blank");
    expect(within(attribution).getByRole("link", { name: "AllSides ratings" })).toHaveAttribute("target", "_blank");
  });

  it("hides the attribution when every source is unrated", async () => {
    const result = A87();
    result.sources.forEach((s) => (s.lean = "unrated"));
    await renderWith(result);
    await screen.findByTestId("tally");
    expect(screen.queryByTestId("allsides-attribution")).toBeNull();
  });

  it("shows conflicts, gaps and the balance counts", async () => {
    const result = A87();
    await renderWith(result);
    await screen.findByTestId("tally");
    expect(screen.getByRole("heading", { name: "Sources disagree" })).toBeInTheDocument();
    expect(screen.getByText(result.conflicts[0].about)).toBeInTheDocument();
    expect(screen.getByText(result.gaps[0].about)).toBeInTheDocument();
    expect(screen.getByTestId("balance")).toHaveTextContent("3 left, 3 center, 0 right, 1 not rated.");
  });

  it("leaves out conflicts, gaps and the balance when the page shows them from research", async () => {
    seed();
    compareMock.mockResolvedValue(A87());
    render(<ComparisonPanel contestId={CONTEST} showResearchSummary={false} />);
    await screen.findByTestId("tally");
    expect(screen.queryByRole("heading", { name: "Sources disagree" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "What the sources could not cover" })).toBeNull();
    expect(screen.queryByTestId("balance")).toBeNull();
    expect(screen.getByTestId("allsides-attribution")).toBeInTheDocument();
  });

  it("shows no election result", async () => {
    await renderWith(A87());
    await screen.findByTestId("tally");
    expect(screen.getByTestId("comparison-panel").textContent).not.toMatch(/\b(passed|failed|won|lost)\b/i);
  });
});

describe("ComparisonPanel: unknowns and uncategorized", () => {
  it("keeps Not sure and not covered under separate headings", async () => {
    const result = A87();
    const subject = result.subjects[0];
    subject.not_answered = ["guns"];
    subject.tally.not_answered = 1;
    subject.tally.total += 1;
    await renderWith(result);
    await screen.findByTestId("tally");
    const notSure = screen.getByRole("heading", { name: "You answered Not sure" }).parentElement!;
    expect(within(notSure).getByText(topicName("guns"))).toBeInTheDocument();
    expect(within(notSure).getByRole("link", { name: "Edit your answers" })).toHaveAttribute("href", "/profile");
    const notCovered = screen.getByRole("heading", { name: "Sources did not cover this" }).parentElement!;
    expect(within(notCovered).getByText(topicName("abortion"))).toBeInTheDocument();
    expect(within(notCovered).queryByText(topicName("guns"))).toBeNull();
  });

  it("lists uncategorized research with its note (real Proposition 134 output)", async () => {
    await renderWith(P134());
    await screen.findByTestId("tally");
    expect(
      screen.getByText(
        "1 research item could not be matched to a survey topic. It is listed below and excluded from the topic count.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("What a yes vote does")).toBeInTheDocument();
  });
});

describe("ComparisonPanel: a candidate race", () => {
  it("shows one block per candidate in research order, same layout, no ranking", async () => {
    const result = A87();
    const base = result.subjects[0];
    result.contest_type = "candidate";
    result.subjects = [
      { ...copy(base), kind: "candidate", candidate_id: "co-2026-us-senate--alex-rivera", name: "Alex Rivera" },
      { ...copy(base), kind: "candidate", candidate_id: "co-2026-us-senate--jordan-lee", name: "Jordan Lee" },
    ];
    await renderWith(result);
    await screen.findAllByTestId("tally");
    const blocks = screen.getAllByTestId("comparison-subject");
    expect(blocks.map((b) => b.getAttribute("data-candidate-id"))).toEqual([
      "co-2026-us-senate--alex-rivera",
      "co-2026-us-senate--jordan-lee",
    ]);
    expect(blocks.map((b) => within(b).getByRole("heading", { level: 3 }).textContent)).toEqual(["Alex Rivera", "Jordan Lee"]);
    expect(blocks.map((b) => within(b).getAllByTestId("badge").length)).toEqual([4, 4]);
    expect(screen.getByTestId("comparison-panel").textContent).not.toMatch(/best match|better match|winner|ranks first/i);
  });
});

describe("tallyLine", () => {
  const tally = { total: 5, compared: 0, matches: 0, differs: 0, mixed: 0, unclear: 0, not_answered: 3, not_in_research: 2, uncategorized: 0 };

  it("says nothing could be compared when compared is 0", () => {
    expect(tallyLine(tally)).toBe("None of your topics could be compared.");
    expect(tallyLine({ ...tally, unclear: 2, not_answered: 1 })).toBe("None of your topics could be compared. 2 topics are unclear.");
  });

  it("counts mixed topics", () => {
    expect(tallyLine({ ...tally, compared: 2, matches: 1, mixed: 1, not_answered: 1, not_in_research: 2 })).toBe(
      "2 of 5 topics could be compared: 1 matches, 1 is mixed.",
    );
  });
});
