import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LOCATION, allConservative } from "@/lib/__tests__/helpers";
import { CONTESTS, contestsFor, getContest } from "@/lib/contests";
import { COUNTY_DIRECTORY_URL } from "@/lib/countyClerks";
import { clearAll, saveProfile } from "@/lib/profileStore";
import { BADGE_TIMEOUT_MS, hasCachedResearch } from "@/lib/researched";
import { SAVED_KEY, getSavedContestIds, saveContest } from "@/lib/savedStore";
import { buildProfile } from "@/lib/scoring";
import type { ProfileLocation } from "@/lib/types";
import { resetNav, router } from "./navMock";
import { AppShell } from "../AppShell";
import { BallotList } from "../BallotList";
import { BANNER_TEXT } from "../ElectionBanner";

vi.mock("next/navigation", async () => (await import("./navMock")).navigationModule);

// Component tests for the Ballot View (BALLOTVIEW_SPEC.md sections 8, 12 and 14, item 5).
const fetchMock = vi.fn<typeof fetch>();
const respond = (status: number) => new Response(status === 200 ? "{}" : null, { status });

function profileAt(location: Partial<ProfileLocation> = {}) {
  saveProfile(
    buildProfile({
      answers: allConservative(),
      context: { first_time_colorado_voter: null },
      tiers: {},
      location: { ...LOCATION, ...location },
    }),
  );
}

const inDistrict = (congressional: string) => ({ districts: { ...LOCATION.districts, congressional } });
const title = (id: string) => getContest(id)!.title;
/** The card for one contest. */
const card = (id: string) => screen.getByRole("link", { name: title(id) }).closest<HTMLElement>(".ballot-item")!;
const titles = () => screen.queryAllByRole("link").filter((a) => a.classList.contains("item-link"));
const groupHeadings = () => screen.queryAllByRole("heading", { level: 2 }).map((h) => h.textContent);

beforeEach(() => {
  resetNav("/ballot");
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => respond(404));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("loading and profile states", () => {
  it("shows the loading message, and resolves nothing, until the profile is ready", () => {
    profileAt();
    // The server render is the not-ready state of useProfile.
    expect(renderToString(<BallotList />)).toBe("<p>Loading your ballot...</p>");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("renders nothing without a profile, leaving the redirect to the route guard", () => {
    const { container } = render(<BallotList />);
    expect(container).toBeEmptyDOMElement();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("page content", () => {
  it("shows the exact election banner and the location with a link to the profile", () => {
    profileAt();
    render(<BallotList />);
    expect(BANNER_TEXT).toBe(
      "This is the ballot for the November 3, 2026 general election. The election has already taken place.",
    );
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
    expect(screen.getByText(/Jefferson County, congressional district 7\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Change address" })).toHaveAttribute("href", "/profile");
  });

  it("lists exactly the user's ballot in ballot order", () => {
    profileAt();
    render(<BallotList />);
    expect(titles().map((a) => a.textContent)).toEqual(contestsFor(LOCATION.districts).map((c) => c.title));
  });

  it("shows each candidate with party in ballot order, and a ticket with both names", () => {
    profileAt();
    render(<BallotList />);
    const senate = within(card("co-2026-us-senate")).getAllByRole("listitem");
    expect(senate.map((li) => li.textContent)).toEqual(
      getContest("co-2026-us-senate")!.candidates.map((c) => `${c.name}, ${c.party}`),
    );
    const ticket = getContest("co-2026-governor")!.candidates[0];
    expect(
      within(card("co-2026-governor")).getByText(`${ticket.name} and ${ticket.running_mate}, ${ticket.party}`),
    ).toBeInTheDocument();
  });

  it("keeps the whole ballot title in the page and toggles the clamp", async () => {
    profileAt();
    render(<BallotList />);
    const item = within(card("co-2026-amendment-87"));
    const text = item.getByText(getContest("co-2026-amendment-87")!.ballot_title!);
    expect(text).toHaveClass("clamped");
    const toggle = item.getByRole("button", { name: "Show full title" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(text).not.toHaveClass("clamped");
    await userEvent.click(item.getByRole("button", { name: "Show less" }));
    expect(text).toHaveClass("clamped");
  });

  it("offers no toggle for a title that fits in three lines", () => {
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(72);
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(72);
    profileAt();
    render(<BallotList />);
    expect(screen.queryByRole("button", { name: "Show full title" })).not.toBeInTheDocument();
  });

  it("shows the table that Amendment 87's title refers to", () => {
    profileAt();
    render(<BallotList />);
    const table = getContest("co-2026-amendment-87")!.ballot_title_table!;
    const shown = within(card("co-2026-amendment-87")).getByRole("table", { name: table.caption });
    expect(within(shown).getAllByRole("row")).toHaveLength(table.rows.length + 1);
    expect(screen.getAllByRole("table")).toHaveLength(1);
  });
});

describe("groups and filter", () => {
  it("shows the groups in order and shows one group at a time", async () => {
    profileAt();
    render(<BallotList />);
    expect(groupHeadings()).toEqual(["Federal", "State", "Measures"]);
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");

    for (const name of ["Federal", "State", "Measures"]) {
      await userEvent.click(screen.getByRole("button", { name }));
      expect(groupHeadings()).toEqual([name]);
      const pressed = within(screen.getByRole("group", { name: "Filter ballot items" })).getAllByRole("button", {
        pressed: true,
      });
      expect(pressed.map((b) => b.textContent)).toEqual([name]);
    }
    expect(titles()).toHaveLength(14);

    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(titles()).toHaveLength(contestsFor(LOCATION.districts).length);
  });
});

describe("opening an item and saving", () => {
  it("links each item to its detail view", () => {
    profileAt();
    render(<BallotList />);
    for (const contest of contestsFor(LOCATION.districts)) {
      expect(screen.getByRole("link", { name: contest.title })).toHaveAttribute("href", `/ballot/${contest.id}`);
    }
  });

  it("keeps the buttons out of the item link, so they do not navigate", async () => {
    profileAt();
    render(<BallotList />);
    const item = within(card("co-2026-amendment-87"));
    const linkClicked = vi.fn();
    item.getByRole("link", { name: title("co-2026-amendment-87") }).addEventListener("click", linkClicked);
    for (const name of [`Save ${title("co-2026-amendment-87")}`, "Show full title"]) {
      const button = item.getByRole("button", { name });
      expect(button.closest("a")).toBeNull();
      // Above the link that is stretched over the card.
      expect(button).toHaveClass("above-link");
      await userEvent.click(button);
    }
    expect(linkClicked).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("saves and unsaves an item and updates the count", async () => {
    profileAt();
    render(<BallotList />);
    expect(screen.getByRole("status")).toHaveTextContent("0 saved");
    const button = screen.getByRole("button", { name: `Save ${title("co-2026-us-senate")}` });
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(button).toHaveTextContent("Saved");
    expect(screen.getByRole("status")).toHaveTextContent("1 saved");
    expect(getSavedContestIds()).toEqual(["co-2026-us-senate"]);
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("status")).toHaveTextContent("0 saved");
  });

  it("shows an error, and keeps working, when the list cannot be written", async () => {
    profileAt();
    render(<BallotList />);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    await userEvent.click(screen.getByRole("button", { name: `Save ${title("co-2026-us-senate")}` }));
    expect(screen.getByRole("alert")).toHaveTextContent(/could not save your list/i);
    expect(screen.getByRole("status")).toHaveTextContent("0 saved");
  });
});

describe("researched badge", () => {
  it("asks once per contest with cached_only=1 and badges only the 200s", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("us-senate")) return respond(200);
      if (url.includes("governor")) return respond(500);
      if (url.includes("treasurer")) throw new TypeError("network down");
      return respond(404);
    });
    profileAt();
    render(<BallotList />);
    expect(await within(card("co-2026-us-senate")).findByText("Researched")).toBeInTheDocument();
    expect(screen.getAllByText("Researched")).toHaveLength(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(
      contestsFor(LOCATION.districts).map((c) => `/api/research/${c.id}?cached_only=1`),
    );
  });

  it("renders the list without waiting for the calls", () => {
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    profileAt();
    render(<BallotList />);
    expect(titles()).toHaveLength(contestsFor(LOCATION.districts).length);
    expect(screen.queryByText("Researched")).not.toBeInTheDocument();
  });

  it("gives every call a signal that aborts when the page unmounts", () => {
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    profileAt();
    const { unmount } = render(<BallotList />);
    const signals = fetchMock.mock.calls.map(([, init]) => init!.signal!);
    expect(signals.every((s) => !s.aborted)).toBe(true);
    unmount();
    expect(signals.every((s) => s.aborted)).toBe(true);
  });

  it("treats a timed-out call as not researched", async () => {
    expect(BADGE_TIMEOUT_MS).toBeGreaterThan(0);
    const hangs: typeof fetch = (_url, init) =>
      new Promise((_resolve, reject) => init!.signal!.addEventListener("abort", () => reject(init!.signal!.reason)));
    await expect(hasCachedResearch("co-2026-us-senate", AbortSignal.timeout(10), hangs)).resolves.toBe(false);
  });
});

describe("county sample ballot link", () => {
  const link = (county: string) => screen.getByRole("link", { name: `${county} County's sample ballot` });

  it("links to the county's sample ballot", () => {
    profileAt();
    render(<BallotList />);
    expect(screen.getByText(/Local races and measures are not in this app\. See/)).toBeInTheDocument();
    expect(link("Jefferson")).toHaveAttribute("href", "https://www.jeffco.us/DocumentCenter/View/59222/2026-GEN-Sample-Ballot-PDF");
  });

  it("falls back to the clerk page when there is no sample ballot URL", () => {
    profileAt({ county_fips: "08013", county_name: "Boulder" });
    render(<BallotList />);
    expect(link("Boulder")).toHaveAttribute("href", "https://bouldercountyvotes.gov");
  });

  it("falls back to the SOS directory for a county missing from the table", () => {
    profileAt({ county_fips: "99999", county_name: "Nowhere" });
    render(<BallotList />);
    expect(link("Nowhere")).toHaveAttribute("href", COUNTY_DIRECTORY_URL);
  });
});

describe("district edge cases and the saved list", () => {
  it.each(["", "9"])("shows statewide contests and the address message for district %j", (district) => {
    profileAt(inDistrict(district));
    render(<BallotList />);
    expect(screen.getByRole("alert")).toHaveTextContent("We could not find your congressional district.");
    expect(screen.getByRole("link", { name: "Check your address on your profile." })).toHaveAttribute("href", "/profile");
    expect(titles()).toHaveLength(CONTESTS.filter((c) => c.district === null).length);
  });

  it("recomputes the ballot and drops saved items when the district changes", async () => {
    profileAt();
    saveContest("co-2026-us-house-7");
    saveContest("co-2026-us-senate");
    render(
      <AppShell>
        <BallotList />
      </AppShell>,
    );
    expect(await screen.findByText("2 saved")).toBeInTheDocument();
    act(() => profileAt(inDistrict("2")));
    expect(screen.getByRole("link", { name: title("co-2026-us-house-2") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: title("co-2026-us-house-7") })).not.toBeInTheDocument();
    expect(screen.getByText("1 saved")).toBeInTheDocument();
    expect(getSavedContestIds()).toEqual(["co-2026-us-senate"]);
  });

  it("drops a saved ID that no longer applies when the app loads", () => {
    profileAt();
    window.localStorage.setItem(
      SAVED_KEY,
      JSON.stringify({ schema_version: 1, contest_ids: ["co-2026-gone", "co-2026-us-senate"], updated_at: "" }),
    );
    render(<AppShell>page</AppShell>);
    expect(JSON.parse(window.localStorage.getItem(SAVED_KEY)!).contest_ids).toEqual(["co-2026-us-senate"]);
  });

  it("removes the saved list when data is cleared while the ballot page is not open", () => {
    profileAt();
    saveContest("co-2026-us-senate");
    resetNav("/profile");
    render(<AppShell>profile page</AppShell>);
    expect(window.localStorage.getItem(SAVED_KEY)).not.toBeNull();
    act(() => clearAll());
    expect(window.localStorage.getItem(SAVED_KEY)).toBeNull();
  });
});
