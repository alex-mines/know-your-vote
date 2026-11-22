import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { geocode } from "@/lib/api";
import { LOCATION, allConservative } from "@/lib/__tests__/helpers";
import { CONTEXT_ITEMS, STATEMENTS, TOPICS } from "@/lib/content";
import { DRAFT_KEY, PROFILE_KEY, getDraft, getProfile, saveDraft, saveProfile } from "@/lib/profileStore";
import { buildProfile } from "@/lib/scoring";
import { newDraft, setLocation } from "@/lib/surveyFlow";
import { navigationModule, resetNav, router } from "./navMock";
import { dragCard, placeAllFromTray } from "./timelineDrag";
import { SurveyFlow } from "../SurveyFlow";

vi.mock("next/navigation", async () => (await import("./navMock")).navigationModule);
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), geocode: vi.fn() }));
const geocodeMock = vi.mocked(geocode);

beforeEach(() => {
  resetNav("/welcome");
  geocodeMock.mockReset();
  geocodeMock.mockResolvedValue(LOCATION);
  void navigationModule;
});

async function enterAddress(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText(/street address/i), "1437 Bannock St, Denver, CO 80202");
  await user.click(screen.getByRole("button", { name: "Continue" }));
}

async function answerStatements(user: ReturnType<typeof userEvent.setup>, label: string, count = STATEMENTS.length) {
  for (let i = 0; i < count; i += 1) await user.click(await screen.findByRole("button", { name: label }));
}

async function answerContext(user: ReturnType<typeof userEvent.setup>) {
  for (let i = 0; i < CONTEXT_ITEMS.length; i += 1) await user.click(await screen.findByRole("button", { name: "Yes" }));
}

describe("SurveyFlow: new user", () => {
  it("starts at the location step with no statement shown", async () => {
    render(<SurveyFlow />);
    expect(await screen.findByLabelText(/street address/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Agree" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel and keep/ })).not.toBeInTheDocument();
  });

  it("shows statements one at a time with progress after the address resolves", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    expect(await screen.findByText(STATEMENTS[0].text)).toBeInTheDocument();
    expect(screen.getByText(`1 of ${STATEMENTS.length + CONTEXT_ITEMS.length}`)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Agree" }));
    expect(await screen.findByText(STATEMENTS[1].text)).toBeInTheDocument();
    expect(screen.queryByText(STATEMENTS[0].text)).not.toBeInTheDocument();
  });

  it("autosaves a draft after every answer and never stores the address", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await user.click(await screen.findByRole("button", { name: "Strongly agree" }));
    await user.click(await screen.findByRole("button", { name: "Not sure" }));
    const draft = getDraft()!;
    expect(draft.index).toBe(2);
    expect(draft.answers).toEqual([
      { statement_id: "s01", stance: 2 },
      { statement_id: "s02", stance: null },
    ]);
    expect(window.localStorage.getItem(DRAFT_KEY)).not.toMatch(/Bannock/);
  });

  it("goes back, shows the saved answer, and allows changing it", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await user.click(await screen.findByRole("button", { name: "Agree" }));
    await user.click(await screen.findByRole("button", { name: "Back" }));
    expect(await screen.findByText(STATEMENTS[0].text)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agree" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Disagree" }));
    expect(getDraft()!.answers).toEqual([{ statement_id: "s01", stance: -1 }]);
  });

  it("returns to the location step from the first statement and offers to keep the location", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await user.click(await screen.findByRole("button", { name: "Back" }));
    await user.click(await screen.findByRole("button", { name: "Keep this location" }));
    expect(await screen.findByText(STATEMENTS[0].text)).toBeInTheDocument();
  });

  it("resumes a saved draft at the same statement with earlier answers kept", async () => {
    saveDraft({
      ...setLocation(newDraft(), LOCATION),
      index: 5,
      answers: STATEMENTS.slice(0, 5).map((s) => ({ statement_id: s.id, stance: 1 as const })),
    });
    render(<SurveyFlow />);
    expect(await screen.findByText(STATEMENTS[5].text)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText(STATEMENTS[4].text)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agree" })).toHaveAttribute("aria-pressed", "true");
  });

  it("completes the survey, saves a profile, clears the draft and goes to the ballot", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Agree");
    await screen.findByText(CONTEXT_ITEMS[0].text);
    await answerContext(user);
    expect(await screen.findByRole("heading", { name: "What matters most to you?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
    placeAllFromTray();
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByTestId("summary")).toBeInTheDocument();
    expect(window.localStorage.getItem(PROFILE_KEY)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Looks right, save" }));
    const profile = getProfile()!;
    expect(profile.status).toBe("complete");
    expect(profile.location).toEqual(LOCATION);
    expect(profile.context.first_time_colorado_voter).toBe(true);
    expect(profile.topics.every((t) => t.tier !== null)).toBe(true);
    expect(profile.importance_unsure).toEqual([]);
    expect(profile.top_issues.length).toBeGreaterThanOrEqual(3);
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
    expect(window.localStorage.getItem(PROFILE_KEY)).not.toMatch(/Bannock/);
    expect(router.push).toHaveBeenCalledWith("/ballot");
  });

  it("builds ties from a shared column and records equal tiers", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Agree");
    await answerContext(user);
    placeAllFromTray();
    await screen.findByTestId("track");
    dragCard(TOPICS[1].id, "column-0");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: "Looks right, save" }));
    const topics = getProfile()!.topics;
    expect(topics[0].tier).toBe(1);
    expect(topics[1].tier).toBe(1);
    expect(topics[2].tier).toBe(2);
  });

  it("lets the user continue without placing anything and records every topic as not sure how important", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Agree");
    await answerContext(user);
    expect(await screen.findByTestId("timeline-feedback")).toHaveTextContent(/You are not sure how important/);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    const summary = within(await screen.findByTestId("summary"));
    expect(summary.getByRole("heading", { name: "Not sure how important" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Looks right, save" }));
    const profile = getProfile()!;
    expect(profile.topics.every((t) => t.tier === null && !t.unsure)).toBe(true);
    expect(profile.importance_unsure).toHaveLength(TOPICS.length);
    expect(profile.top_issues).toEqual([]);
    expect(profile.not_sure).toEqual([]);
  });

  it("keeps partly placed topics: placed ones get tiers, the rest are not sure how important", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Agree");
    await answerContext(user);
    await screen.findByTestId("track");
    dragCard("guns", "gap-0");
    expect(screen.getByTestId("timeline-feedback")).toHaveTextContent("You place Gun policy as your most important issue.");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: "Looks right, save" }));
    const profile = getProfile()!;
    expect(profile.topics.find((t) => t.topic_id === "guns")!.tier).toBe(1);
    expect(profile.importance_unsure).not.toContain("guns");
    expect(profile.importance_unsure).toHaveLength(TOPICS.length - 1);
    expect(profile.top_issues).toEqual(["guns"]);
  });

  it("skips the timeline when every statement is Not sure and saves a profile with no tiers", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Not sure");
    await answerContext(user);
    expect(await screen.findByRole("heading", { name: "Your summary" })).toBeInTheDocument();
    expect(screen.queryByTestId("tray")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("summary")).getByText("No issues ranked.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Looks right, save" }));
    const profile = getProfile()!;
    expect(profile.not_sure).toHaveLength(TOPICS.length);
    expect(profile.axes.fiscal.score).toBeNull();
  });

  it("edit my answers returns to the first statement with answers kept", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Agree");
    await answerContext(user);
    placeAllFromTray();
    await user.click(await screen.findByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: "Edit my answers" }));
    expect(await screen.findByText(STATEMENTS[0].text)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agree" })).toHaveAttribute("aria-pressed", "true");
  });

  it("returns changed answers to the timeline with new topics in the tray and old placements kept", async () => {
    const user = userEvent.setup();
    const answers = STATEMENTS.map((s) => ({ statement_id: s.id, stance: s.topic_id === "guns" ? null : (1 as const) }));
    saveDraft({
      ...setLocation(newDraft(), LOCATION),
      step: "timeline",
      index: 23,
      answers,
      tiers: { taxes_spending: 1 },
    });
    render(<SurveyFlow />);
    const tray = within(await screen.findByTestId("tray"));
    expect(tray.queryByText("Gun policy")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("track")).getByText("Taxes and state spending")).toBeInTheDocument();
    expect(tray.getByText("Business, wages and regulation")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Back" }));
  });

  it("shows a storage error and does not navigate when saving the profile fails", async () => {
    const user = userEvent.setup();
    render(<SurveyFlow />);
    await enterAddress(user);
    await answerStatements(user, "Not sure");
    await answerContext(user);
    const original = Storage.prototype.setItem;
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === PROFILE_KEY) throw new DOMException("full", "QuotaExceededError");
      return original.call(this, key, value);
    });
    await user.click(await screen.findByRole("button", { name: "Looks right, save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not save/i);
    expect(router.push).not.toHaveBeenCalled();
    expect(getProfile()).toBeNull();
    spy.mockRestore();
  });
});

describe("SurveyFlow: returning users", () => {
  const stored = () =>
    buildProfile({ answers: allConservative(), context: { first_time_colorado_voter: false }, tiers: { guns: 1 }, location: LOCATION });

  it("redo mode keeps the old profile, prefills the location and offers to keep it", async () => {
    const user = userEvent.setup();
    const old = stored();
    saveProfile(old);
    render(<SurveyFlow />);
    expect(await screen.findByText(/Current location: Jefferson County/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep this location" }));
    expect(await screen.findByText(STATEMENTS[0].text)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agree" })).toHaveAttribute("aria-pressed", "false");
    await user.click(screen.getByRole("button", { name: "Disagree" }));
    expect(getProfile()!.profile_hash).toBe(old.profile_hash);
  });

  it("cancelling a redo keeps the old profile and removes the draft", async () => {
    const user = userEvent.setup();
    const old = stored();
    saveProfile(old);
    render(<SurveyFlow />);
    await user.click(await screen.findByRole("button", { name: "Keep this location" }));
    await user.click(await screen.findByRole("button", { name: "Disagree" }));
    await user.click(screen.getByRole("button", { name: "Cancel and keep my current profile" }));
    expect(getDraft()).toBeNull();
    expect(getProfile()!.profile_hash).toBe(old.profile_hash);
    expect(router.push).toHaveBeenCalledWith("/profile");
  });

  it("replaces the profile only after the redo is confirmed", async () => {
    const user = userEvent.setup();
    const old = stored();
    saveProfile(old);
    render(<SurveyFlow />);
    await user.click(await screen.findByRole("button", { name: "Keep this location" }));
    await answerStatements(user, "Disagree");
    await answerContext(user);
    placeAllFromTray();
    await user.click(await screen.findByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: "Looks right, save" }));
    expect(getProfile()!.profile_hash).not.toBe(old.profile_hash);
    expect(router.push).toHaveBeenCalledWith("/ballot");
  });

  it("explains an outdated saved profile", async () => {
    window.localStorage.setItem(PROFILE_KEY, JSON.stringify({ schema_version: 0 }));
    render(<SurveyFlow />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Your saved profile is outdated");
    expect(screen.queryByRole("button", { name: /Cancel and keep/ })).not.toBeInTheDocument();
  });
});
