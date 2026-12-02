import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LOCATION, allConservative } from "@/lib/__tests__/helpers";
import { getContest } from "@/lib/contests";
import { DRAFT_KEY, clearAll, saveDraft, saveProfile } from "@/lib/profileStore";
import { SAVED_KEY, bindSavedToProfile, saveContest, unsaveContest } from "@/lib/savedStore";
import { buildProfile } from "@/lib/scoring";
import { newDraft } from "@/lib/surveyFlow";
import { resetNav, router } from "./navMock";
import { Dashboard } from "../Dashboard";
import { BANNER_TEXT } from "../ElectionBanner";

vi.mock("next/navigation", async () => (await import("./navMock")).navigationModule);

// Component tests for the Dashboard (BALLOTVIEW_SPEC.md section 8.10). LOCATION is congressional district 7.
const SENATE = "co-2026-us-senate";
const HOUSE_7 = "co-2026-us-house-7";
const GOVERNOR = "co-2026-governor";
const A87 = "co-2026-amendment-87";
const NN = "co-2026-proposition-nn";

const profileIn = (congressional = "7") =>
  saveProfile(
    buildProfile({
      answers: allConservative(),
      context: { first_time_colorado_voter: null },
      tiers: { guns: 1 },
      location: { ...LOCATION, districts: { ...LOCATION.districts, congressional } },
    }),
  );
const title = (id: string) => getContest(id)!.title;
const itemTitles = () => screen.queryAllByRole("heading", { level: 4 }).map((h) => h.textContent);
const card = (id: string) => screen.getByRole("link", { name: title(id) }).closest<HTMLElement>(".saved-item")!;

beforeEach(() => {
  resetNav("/dashboard");
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("profile states", () => {
  it("shows the loading message until the profile is ready", () => {
    profileIn();
    expect(renderToString(<Dashboard />)).toBe("<p>Loading your dashboard...</p>");
  });

  it("renders nothing without a profile (the route guard redirects)", () => {
    const { container } = render(<Dashboard />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("saved items", () => {
  it("shows the empty state with a link to the ballot, and disables Export PDF", () => {
    profileIn();
    render(<Dashboard />);
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
    expect(screen.getByText(/You have not saved any ballot items/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open your ballot" })).toHaveAttribute("href", "/ballot");
    expect(screen.getByRole("button", { name: "Export PDF" })).toBeDisabled();
  });

  it("lists only saved items, grouped, in ballot order, with the count", () => {
    profileIn();
    for (const id of [NN, A87, GOVERNOR, HOUSE_7, SENATE]) saveContest(id);
    render(<Dashboard />);
    expect(screen.getByRole("status")).toHaveTextContent("5 saved.");
    expect(screen.queryAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(
      expect.arrayContaining(["Federal", "State", "Measures"]),
    );
    expect(itemTitles()).toEqual([SENATE, HOUSE_7, GOVERNOR, A87, NN].map(title));
    expect(screen.queryByRole("link", { name: title("co-2026-treasurer") })).toBeNull();
  });

  it("hides a group with no saved items", () => {
    profileIn();
    saveContest(A87);
    render(<Dashboard />);
    const groups = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(groups).toContain("Measures");
    expect(groups).not.toContain("Federal");
    expect(groups).not.toContain("State");
  });

  it("shows every candidate with party and running mate, and links to the detail route", () => {
    profileIn();
    saveContest(GOVERNOR);
    render(<Dashboard />);
    const governor = getContest(GOVERNOR)!;
    expect(screen.getByRole("link", { name: governor.title })).toHaveAttribute("href", `/ballot/${GOVERNOR}`);
    const items = within(card(GOVERNOR)).getAllByRole("listitem");
    expect(items).toHaveLength(governor.candidates.length);
    const first = governor.candidates[0];
    expect(items[0]).toHaveTextContent(
      `${first.running_mate ? `${first.name} and ${first.running_mate}` : first.name}, ${first.party}`,
    );
  });

  it("shows a measure's full ballot title, unclamped, and its table", () => {
    profileIn();
    saveContest(A87);
    render(<Dashboard />);
    const measure = getContest(A87)!;
    const text = within(card(A87)).getByText(measure.ballot_title!);
    expect(text).not.toHaveClass("clamped");
    expect(within(card(A87)).getByRole("table")).toBeInTheDocument();
    expect(within(card(A87)).getAllByRole("row")).toHaveLength(measure.ballot_title_table!.rows.length + 1);
    expect(screen.queryByRole("button", { name: /Show full title/ })).toBeNull();
  });

  it("updates when the saved list changes", () => {
    profileIn();
    saveContest(SENATE);
    render(<Dashboard />);
    act(() => saveContest(A87));
    expect(itemTitles()).toEqual([title(SENATE), title(A87)]);
    act(() => unsaveContest(SENATE));
    expect(itemTitles()).toEqual([title(A87)]);
  });

  it("drops items that leave the ballot after a district change", () => {
    profileIn("7");
    saveContest(SENATE);
    saveContest(HOUSE_7);
    const unbind = bindSavedToProfile();
    render(<Dashboard />);
    act(() => profileIn("3"));
    expect(itemTitles()).toEqual([title(SENATE)]);
    unbind();
  });

  it("never writes the saved list", () => {
    profileIn();
    saveContest(SENATE);
    const before = window.localStorage.getItem(SAVED_KEY);
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    render(<Dashboard />);
    expect(setItem.mock.calls.filter(([key]) => key === SAVED_KEY)).toEqual([]);
    expect(window.localStorage.getItem(SAVED_KEY)).toBe(before);
  });
});

describe("alignment summary and actions", () => {
  it("shows the alignment summary from the profile", () => {
    profileIn();
    render(<Dashboard />);
    expect(screen.getByRole("heading", { name: "Your alignment summary" })).toBeInTheDocument();
    expect(screen.getByTestId("summary")).toHaveTextContent("Fiscal views");
  });

  it("Export PDF opens the print dialog", async () => {
    profileIn();
    saveContest(SENATE);
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    render(<Dashboard />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Export PDF" }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("keeps the buttons out of the printed page", () => {
    profileIn();
    render(<Dashboard />);
    expect(screen.getByRole("button", { name: "Export PDF" }).closest(".no-print")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Redo survey" }).closest(".no-print")).not.toBeNull();
  });

  it("Redo survey clears a stale draft and opens the survey", async () => {
    profileIn();
    saveDraft(newDraft());
    render(<Dashboard />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Redo survey" }));
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
    expect(router.push).toHaveBeenCalledWith("/welcome");
  });

  it("links to the county sample ballot for local races", () => {
    profileIn();
    render(<Dashboard />);
    expect(screen.getByText(/Local races and measures are not in this app/)).toBeInTheDocument();
  });

  it("renders nothing after Clear all my data", () => {
    profileIn();
    const { container } = render(<Dashboard />);
    act(() => clearAll());
    expect(container).toBeEmptyDOMElement();
  });
});
