import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LOCATION, allConservative } from "@/lib/__tests__/helpers";
import { getContest } from "@/lib/contests";
import { saveProfile } from "@/lib/profileStore";
import { fetchResearch } from "@/lib/research";
import { getSavedContestIds } from "@/lib/savedStore";
import { buildProfile } from "@/lib/scoring";
import { COLLECTING, DetailView, NOT_FOUND } from "../DetailView";
import { BANNER_TEXT } from "../ElectionBanner";
import amendment87 from "./fixtures/research-amendment-87.json";
import senate from "./fixtures/research-us-senate.json";

// The comparison and chat panels have their own tests. Here they are stubs that record their props.
vi.mock("../ComparisonPanel", () => ({
  ComparisonPanel: ({ contestId, showResearchSummary }: { contestId: string; showResearchSummary?: boolean }) => (
    <section data-testid="comparison-stub" data-summary={String(showResearchSummary)}>
      {contestId}
    </section>
  ),
}));
const chatMounts = vi.hoisted(() => ({ count: 0 }));
vi.mock("../ChatPanel", async () => {
  const { useEffect } = await import("react");
  return {
    ChatPanel: ({ contestId, contestTitle }: { contestId: string; contestTitle: string }) => {
      useEffect(() => {
        chatMounts.count += 1;
      }, []);
      return (
        <section data-testid="chat-stub">
          {contestId}|{contestTitle}
        </section>
      );
    },
  };
});

const A87 = "co-2026-amendment-87";
const SENATE = "co-2026-us-senate";
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

beforeEach(() => {
  chatMounts.count = 0;
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function seedProfile() {
  saveProfile(buildProfile({ answers: allConservative(), context: { first_time_colorado_voter: null }, tiers: {}, location: LOCATION }));
}

const research = () => screen.getByTestId("research-section");

describe("DetailView: contest", () => {
  it("shows a message, not a crash, for an unknown ID and makes no request", () => {
    render(<DetailView contestId="co-2026-nope" />);
    expect(screen.getByRole("alert")).toHaveTextContent(NOT_FOUND);
    expect(screen.getByRole("link", { name: "Back to your ballot" })).toHaveAttribute("href", "/ballot");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows a measure's full ballot title and title table, the banner and both panels", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    const contest = getContest(A87)!;
    render(<DetailView contestId={A87} />);
    expect(screen.getByRole("heading", { level: 1, name: contest.title })).toBeInTheDocument();
    expect(screen.getByText(contest.ballot_title!)).toBeInTheDocument();
    expect(screen.getByText(contest.ballot_title_table!.caption)).toBeInTheDocument();
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
    expect(screen.getByTestId("comparison-stub")).toHaveTextContent(A87);
    for (const link of screen.getAllByRole("link").filter((a) => contest.official_urls.includes(a.getAttribute("href")!))) {
      expect(link).toHaveAttribute("target", "_blank");
    }
    await screen.findByText(COLLECTING);
  });

  it("offers no Save button for a contest outside the user's districts", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    seedProfile();
    const other = ["co-2026-us-house-1", "co-2026-us-house-2"].find((id) => getContest(id)!.district!.id !== LOCATION.districts.congressional)!;
    render(<DetailView contestId={other} />);
    expect(screen.queryByRole("button", { name: /^Save / })).toBeNull();
    expect(screen.getByText("Not on your ballot")).toBeInTheDocument();
    await screen.findByText(COLLECTING);
  });

  it("lists the candidates from the contest file in ballot order", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    const contest = getContest(SENATE)!;
    render(<DetailView contestId={SENATE} />);
    const items = within(screen.getByTestId("ballot-candidates")).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(contest.candidates.map((c) => `${c.name}, ${c.party}`));
    await screen.findByText(COLLECTING);
  });

  it("saves and unsaves the contest", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    seedProfile();
    const user = userEvent.setup();
    render(<DetailView contestId={A87} />);
    const button = screen.getByRole("button", { name: `Save ${getContest(A87)!.title}` });
    expect(button).toHaveAttribute("aria-pressed", "false");
    await user.click(button);
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(getSavedContestIds()).toContain(A87);
    await user.click(button);
    expect(getSavedContestIds()).not.toContain(A87);
  });
});

describe("DetailView: layout and chat", () => {
  it("puts How this fits you right after the official text, before the research", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    render(<DetailView contestId={A87} />);
    const official = screen.getByRole("heading", { name: "Ballot title" });
    const fit = screen.getByTestId("comparison-stub");
    expect(official.compareDocumentPosition(fit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(fit.compareDocumentPosition(research()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await screen.findByText(COLLECTING);
  });

  it("keeps the chat closed and unloaded until the button is pressed", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    render(<DetailView contestId={A87} />);
    expect(screen.queryByTestId("chat-stub")).toBeNull();
    expect(screen.getByRole("button", { name: "Ask about this contest" })).toHaveAttribute("aria-expanded", "false");
    await screen.findByText(COLLECTING);
  });

  it("opens the chat for this contest, and Close and Escape hide it with focus back on the button", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    const user = userEvent.setup();
    render(<DetailView contestId={A87} />);
    const launcher = screen.getByRole("button", { name: "Ask about this contest" });
    await user.click(launcher);
    const dialog = screen.getByRole("dialog", { name: `Chat about ${getContest(A87)!.title}` });
    expect(within(dialog).getByTestId("chat-stub")).toHaveTextContent(`${A87}|${getContest(A87)!.title}`);
    expect(launcher).toHaveAttribute("aria-expanded", "true");
    expect(dialog).toHaveFocus();

    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(launcher).toHaveFocus();
    expect(launcher).toHaveAttribute("aria-expanded", "false");

    await user.click(launcher);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(launcher).toHaveFocus();
  });

  it("keeps the same chat mounted across close and reopen, so the conversation is not lost", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    const user = userEvent.setup();
    render(<DetailView contestId={A87} />);
    const launcher = screen.getByRole("button", { name: "Ask about this contest" });
    await user.click(launcher);
    const stub = screen.getByTestId("chat-stub");
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(stub).toBeInTheDocument();
    await user.click(launcher);
    expect(screen.getByTestId("chat-stub")).toBe(stub);
    expect(chatMounts.count).toBe(1);
  });
});

describe("DetailView: research", () => {
  it("asks for cached research only and shows the collecting state on a 404", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    render(<DetailView contestId={A87} />);
    expect(await within(research()).findByText(COLLECTING)).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[0][0])).toBe(`/api/research/${A87}?cached_only=1`);
  });

  it("shows a measure's sections with new-tab citations, lean labels and the attribution (real Amendment 87)", async () => {
    fetchMock.mockResolvedValue(json(amendment87));
    render(<DetailView contestId={A87} />);
    await within(research()).findByRole("heading", { name: "What it does" });
    for (const name of ["A yes vote", "A no vote", "Fiscal impact", "Arguments for", "Arguments against", "Supporters", "Opponents"]) {
      expect(within(research()).getByRole("heading", { name })).toBeInTheDocument();
    }
    const claim = amendment87.measure.summary[0];
    expect(within(research()).getByText(claim.text)).toBeInTheDocument();
    const source = amendment87.sources.find((s) => s.id === claim.citations[0].source_id)!;
    const link = within(research()).getAllByRole("link", { name: source.title })[0];
    expect(link).toHaveAttribute("href", source.url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(research()).getAllByText(claim.citations[0].quote).length).toBeGreaterThan(0);
    if (source.lean === "unrated") expect(link.parentElement).toHaveTextContent(`${source.outlet}, Not rated`);
    expect(within(research()).getByTestId("research-attribution")).toHaveTextContent("AllSides Media Bias Ratings by AllSides.com");
  });

  it("always shows conflicts with both sides cited, gaps and the balance, once (real Amendment 87)", async () => {
    fetchMock.mockResolvedValue(json(amendment87));
    render(<DetailView contestId={A87} />);
    const conflicts = await within(research()).findByTestId("research-conflicts");
    const conflict = amendment87.conflicts[0];
    expect(within(conflicts).getByText(conflict.about)).toBeInTheDocument();
    const all = [
      ...amendment87.measure.summary, ...amendment87.measure.yes_effect, ...amendment87.measure.no_effect,
      ...amendment87.measure.fiscal_impact, ...amendment87.measure.arguments_for, ...amendment87.measure.arguments_against,
      ...amendment87.measure.supporters.flatMap((p) => p.claims), ...amendment87.measure.opponents.flatMap((p) => p.claims),
    ];
    for (const id of conflict.claim_ids) {
      const claim = all.find((c) => c.id === id)!;
      expect(within(conflicts).getByText(claim.text)).toBeInTheDocument();
      const source = amendment87.sources.find((s) => s.id === claim.citations[0].source_id)!;
      expect(within(conflicts).getAllByRole("link", { name: source.title })[0]).toHaveAttribute("target", "_blank");
    }
    const gaps = within(research()).getByTestId("research-gaps");
    for (const gap of amendment87.gaps) expect(within(gaps).getByText(gap.about)).toBeInTheDocument();
    expect(within(gaps).getByText(`Searched for: ${amendment87.gaps[0].searched_for}`)).toBeInTheDocument();
    expect(within(research()).getByTestId("research-balance")).toHaveTextContent("Sources used: 3 left, 3 center, 0 right, 1 not rated.");
    // The comparison stub renders nothing of its own, so these come from the research alone, once.
    expect(screen.getAllByRole("heading", { name: "Sources disagree" })).toHaveLength(1);
    expect(screen.getAllByRole("heading", { name: "What the sources could not cover" })).toHaveLength(1);
  });

  it("asks the comparison panel to leave out what the research section shows", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
    render(<DetailView contestId={A87} />);
    expect(screen.getByTestId("comparison-stub")).toHaveAttribute("data-summary", "false");
    await screen.findByText(COLLECTING);
  });

  it("shows no election result even when the stored research has one", async () => {
    const result = copy(amendment87) as Record<string, unknown>;
    result.outcome = { result: "passed", detail: "Amendment 87 passed with 55 percent.", claims: [] };
    fetchMock.mockResolvedValue(json(result));
    render(<DetailView contestId={A87} />);
    await within(research()).findByRole("heading", { name: "What it does" });
    expect(screen.queryByText(/passed with 55 percent/)).toBeNull();
  });

  it("gives every candidate the same layout in research order, with no ranking", async () => {
    fetchMock.mockResolvedValue(json(senate));
    render(<DetailView contestId={SENATE} />);
    await within(research()).findAllByTestId("research-candidate");
    const blocks = within(research()).getAllByTestId("research-candidate");
    expect(blocks.map((b) => b.getAttribute("data-candidate-id"))).toEqual(senate.candidate.candidates.map((c) => c.candidate_id));
    expect(blocks.map((b) => within(b).getByRole("heading", { level: 3 }).textContent)).toEqual(
      senate.candidate.candidates.map((c) => c.name),
    );
    expect(research().textContent).not.toMatch(/best match|better match|winner|ranks first/i);
  });

  it("hides the attribution when every source is unrated", async () => {
    const result = copy(amendment87);
    result.sources.forEach((s) => (s.lean = "unrated"));
    fetchMock.mockResolvedValue(json(result));
    render(<DetailView contestId={A87} />);
    await within(research()).findByRole("heading", { name: "What it does" });
    expect(within(research()).queryByTestId("research-attribution")).toBeNull();
  });
});

describe("fetchResearch", () => {
  it("returns the result on a 200 and null otherwise", async () => {
    const fetcher = vi.fn<typeof fetch>();
    fetcher.mockResolvedValueOnce(json(amendment87));
    expect((await fetchResearch(A87, undefined, fetcher))?.contest_id).toBe(A87);
    fetcher.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: "NOT_BUILT" } }), { status: 404 }));
    expect(await fetchResearch(A87, undefined, fetcher)).toBeNull();
    fetcher.mockRejectedValueOnce(new TypeError("offline"));
    expect(await fetchResearch(A87, undefined, fetcher)).toBeNull();
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(3));
    expect(String(fetcher.mock.calls[0][0])).toContain("cached_only=1");
  });
});
