import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { geocode } from "@/lib/api";
import { LOCATION } from "@/lib/__tests__/helpers";
import { STATEMENTS } from "@/lib/content";
import { DRAFT_KEY, PROFILE_KEY, getProfile, onProfileChange, saveDraft, saveProfile } from "@/lib/profileStore";
import { buildProfile } from "@/lib/scoring";
import { newDraft } from "@/lib/surveyFlow";
import type { Stance } from "@/lib/types";
import { resetNav, router } from "./navMock";
import { ProfilePage } from "../ProfilePage";
import { dragCard, placeAtEnd } from "./timelineDrag";

vi.mock("next/navigation", async () => (await import("./navMock")).navigationModule);
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), geocode: vi.fn() }));
const geocodeMock = vi.mocked(geocode);

const TIERS = { taxes_spending: 1, business_labor: 1, healthcare: 2, education: 3, abortion: 3, immigration: 4, crime_drugs: 5, energy_climate: 6, water_lands: 6, elections: 7 };

function seed(overrides: Record<string, Stance | null> = {}) {
  const answers = STATEMENTS.map((s) => ({
    statement_id: s.id,
    stance: s.id in overrides ? overrides[s.id] : s.topic_id === "guns" || s.topic_id === "gender_lgbtq" ? null : (1 as Stance),
  }));
  const profile = buildProfile({ answers, context: { first_time_colorado_voter: true }, tiers: TIERS, location: LOCATION });
  saveProfile(profile);
  return profile;
}

async function change(user: ReturnType<typeof userEvent.setup>, statementId: string, stanceName: string) {
  const statement = STATEMENTS.find((s) => s.id === statementId)!;
  await user.click(screen.getByRole("button", { name: `Change answer: ${statement.text}` }));
  const card = within(await screen.findByRole("region", { name: statement.text }));
  await user.click(card.getByRole("button", { name: stanceName }));
}

beforeEach(() => {
  resetNav("/profile");
  geocodeMock.mockReset();
});

describe("ProfilePage: viewing", () => {
  it("renders nothing without a profile", () => {
    const { container } = render(<ProfilePage />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows summary, answers by topic, issue order and location", () => {
    seed();
    render(<ProfilePage />);
    expect(screen.getByRole("heading", { name: "Summary" })).toBeInTheDocument();
    expect(screen.getByTestId("summary")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Gun policy" })).toBeInTheDocument();
    expect(screen.getByText("Jefferson County · Congressional 7 · Senate 20 · House 23")).toBeInTheDocument();
    expect(screen.getByTestId("track")).toBeInTheDocument();
    const notSure = within(screen.getByTestId("summary")).getByRole("heading", { name: "Not sure" }).parentElement!;
    expect(within(notSure).getByText("Gun policy")).toBeInTheDocument();
  });

  it("shows the saved date, the section menu and every district", () => {
    seed();
    render(<ProfilePage />);
    expect(screen.getByText(/^Last saved /)).toBeInTheDocument();
    const nav = within(screen.getByRole("navigation", { name: "Profile sections" }));
    for (const name of ["Summary", "Your answers", "Issue order", "Location", "Actions"]) {
      expect(nav.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(nav.getByRole("link", { name: "Summary" })).toHaveAttribute("aria-current", "true");
    const location = within(screen.getByRole("region", { name: "Location" }));
    expect(location.getByText("Congressional district").nextElementSibling).toHaveTextContent("7");
    expect(location.getByText("State senate district").nextElementSibling).toHaveTextContent("20");
    expect(location.getByText("State house district").nextElementSibling).toHaveTextContent("23");
  });

  it("groups answers by topic with an answered count", () => {
    seed();
    render(<ProfilePage />);
    const guns = screen.getByRole("heading", { name: "Gun policy" }).closest("summary")!;
    expect(guns).toHaveTextContent("0 of 2 answered");
    const taxes = screen.getByRole("heading", { name: "Taxes and state spending" }).closest("summary")!;
    expect(taxes).toHaveTextContent("3 of 3 answered");
  });

  it("shows each stored stance by name and Not sure for null", () => {
    seed({ s01: -2 });
    render(<ProfilePage />);
    const s01 = screen.getByText(STATEMENTS[0].text).closest("li")!;
    expect(within(s01).getByText("Strongly disagree")).toBeInTheDocument();
    const s14 = screen.getByText(STATEMENTS.find((s) => s.id === "s14")!.text).closest("li")!;
    expect(within(s14).getByText("Not sure")).toBeInTheDocument();
  });
});

describe("ProfilePage: editing answers", () => {
  it("changing a placed topic updates the summary live and saves a new hash", async () => {
    const user = userEvent.setup();
    const before = seed();
    render(<ProfilePage />);
    expect(screen.queryByTestId("save-bar")).not.toBeInTheDocument();
    const status = screen.getByRole("status");
    expect(status).toBeEmptyDOMElement();
    await change(user, "s01", "Strongly disagree");
    expect(screen.getByTestId("save-bar")).toHaveTextContent("You have unsaved changes.");
    expect(getProfile()!.profile_hash).toBe(before.profile_hash);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const after = getProfile()!;
    expect(after.profile_hash).not.toBe(before.profile_hash);
    expect(after.answers.find((a) => a.statement_id === "s01")!.stance).toBe(-2);
    await waitFor(() => expect(status).toHaveTextContent("Your changes are saved."));
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("a topic that gains its first answer lands in the tray and saves as not sure how important", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    await change(user, "s14", "Agree");
    expect(within(screen.getByTestId("tray")).getByText("Gun policy")).toBeInTheDocument();
    expect(screen.getByTestId("timeline-feedback")).toHaveTextContent("You are not sure how important Gun policy is.");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const saved = getProfile()!;
    expect(saved.topics.find((t) => t.topic_id === "guns")).toMatchObject({ unsure: false, tier: null });
    expect(saved.importance_unsure).toEqual(["guns"]);
    expect(saved.not_sure).not.toContain("guns");
  });

  it("placing the new topic on the track saves a tier for it", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    await change(user, "s14", "Agree");
    placeAtEnd("guns");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const saved = getProfile()!;
    expect(saved.topics.find((t) => t.topic_id === "guns")).toMatchObject({ unsure: false, tier: 8 });
    expect(saved.importance_unsure).toEqual([]);
  });

  it("removing a placed topic from the track saves it as not sure how important", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    const { fireEvent } = await import("@testing-library/react");
    fireEvent.dragStart(screen.getByTestId("card-elections"));
    fireEvent.drop(screen.getByTestId("tray"));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const saved = getProfile()!;
    expect(saved.topics.find((t) => t.topic_id === "elections")!.tier).toBeNull();
    expect(saved.importance_unsure).toContain("elections");
    expect(saved.top_issues).not.toContain("elections");
  });

  it("a topic that becomes Not sure leaves the timeline and tiers stay dense", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    for (const id of ["s20"]) await change(user, id, "Not sure");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const saved = getProfile()!;
    const energy = saved.topics.find((t) => t.topic_id === "energy_climate")!;
    expect(energy).toMatchObject({ unsure: true, tier: null });
    expect(saved.not_sure).toContain("energy_climate");
    const tiers = [...new Set(saved.topics.flatMap((t) => (t.tier === null ? [] : [t.tier])))].sort((a, b) => a - b);
    expect(tiers).toEqual(tiers.map((_, i) => i + 1));
  });

  it("discard restores stored answers", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    await change(user, "s01", "Strongly disagree");
    await user.click(screen.getByRole("button", { name: "Discard changes" }));
    const s01 = screen.getByText(STATEMENTS[0].text).closest("li")!;
    expect(within(s01).getByText("Agree")).toBeInTheDocument();
    expect(screen.queryByTestId("save-bar")).not.toBeInTheDocument();
  });

  it("cancelling an inline edit changes nothing", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    await user.click(screen.getByRole("button", { name: `Change answer: ${STATEMENTS[0].text}` }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: STATEMENTS[0].text })).not.toBeInTheDocument();
    expect(screen.queryByTestId("save-bar")).not.toBeInTheDocument();
  });

  it("reordering the timeline saves new tiers", async () => {
    const user = userEvent.setup();
    const before = seed();
    render(<ProfilePage />);
    dragCard("elections", "gap-0");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const after = getProfile()!;
    expect(after.profile_hash).not.toBe(before.profile_hash);
  });

  it("fires onProfileChange when saving", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    const listener = vi.fn();
    onProfileChange(listener);
    await change(user, "s01", "Disagree");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(listener).toHaveBeenCalled();
  });
});

describe("ProfilePage: address", () => {
  const moved = { ...LOCATION, county_fips: "08031", county_name: "Denver", districts: { congressional: "1", state_senate: "31", state_house: "6" } };

  async function startChange(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole("button", { name: "Change address" }));
    await user.type(screen.getByLabelText(/street address/i), "1437 Bannock St, Denver, CO");
    await user.click(screen.getByRole("button", { name: "Look up address" }));
  }

  it("warns when districts differ and saves only after confirmation", async () => {
    const user = userEvent.setup();
    const before = seed();
    geocodeMock.mockResolvedValue(moved);
    render(<ProfilePage />);
    const listener = vi.fn();
    onProfileChange(listener);
    await startChange(user);
    const dialog = await screen.findByRole("alertdialog", { name: "Confirm new location" });
    expect(dialog).toHaveTextContent("Your ballot may change. Saved ballot items that no longer apply will be removed.");
    expect(getProfile()!.location.county_name).toBe("Jefferson");
    expect(listener).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Confirm new location" }));
    const after = getProfile()!;
    expect(after.location.county_name).toBe("Denver");
    expect(after.location.districts.congressional).toBe("1");
    expect(after.profile_hash).not.toBe(before.profile_hash);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Denver County · Congressional 1 · Senate 31 · House 6")).toBeInTheDocument();
  });

  it("cancelling the warning keeps the old location", async () => {
    const user = userEvent.setup();
    seed();
    geocodeMock.mockResolvedValue(moved);
    render(<ProfilePage />);
    await startChange(user);
    const dialog = await screen.findByRole("alertdialog", { name: "Confirm new location" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(getProfile()!.location.county_name).toBe("Jefferson");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("applies an unchanged-district address without a warning and keeps the hash", async () => {
    const user = userEvent.setup();
    const before = seed();
    geocodeMock.mockResolvedValue({ ...LOCATION, geocoded_at: "2030-01-01T00:00:00.000Z" });
    render(<ProfilePage />);
    await startChange(user);
    await waitFor(() => expect(getProfile()!.location.geocoded_at).toBe("2030-01-01T00:00:00.000Z"));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(getProfile()!.profile_hash).toBe(before.profile_hash);
  });

  it("address change does not save unsaved answer edits", async () => {
    const user = userEvent.setup();
    seed();
    geocodeMock.mockResolvedValue(moved);
    render(<ProfilePage />);
    await change(user, "s01", "Strongly disagree");
    await startChange(user);
    await user.click(await screen.findByRole("button", { name: "Confirm new location" }));
    expect(getProfile()!.answers.find((a) => a.statement_id === "s01")!.stance).toBe(1);
  });

  it("shows geocoder errors inline", async () => {
    const user = userEvent.setup();
    seed();
    const { GeocodeError } = await import("@/lib/api");
    geocodeMock.mockRejectedValue(new GeocodeError("NOT_IN_CO"));
    render(<ProfilePage />);
    await startChange(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("This address is not in Colorado.");
    expect(getProfile()!.location.county_name).toBe("Jefferson");
  });
});

describe("ProfilePage: redo and clear", () => {
  it("redo clears any stale draft and opens the survey", async () => {
    const user = userEvent.setup();
    const before = seed();
    saveDraft(newDraft());
    render(<ProfilePage />);
    await user.click(screen.getByRole("button", { name: "Redo survey" }));
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
    expect(router.push).toHaveBeenCalledWith("/welcome");
    expect(getProfile()!.profile_hash).toBe(before.profile_hash);
  });

  it("clear asks for confirmation first and can be dismissed", async () => {
    const user = userEvent.setup();
    seed();
    render(<ProfilePage />);
    await user.click(screen.getByRole("button", { name: "Clear all my data" }));
    expect(screen.getByRole("alertdialog", { name: "Confirm clearing data" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep my data" }));
    expect(window.localStorage.getItem(PROFILE_KEY)).not.toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("clear removes profile and draft, fires the change event and goes to welcome", async () => {
    const user = userEvent.setup();
    seed();
    saveDraft(newDraft());
    render(<ProfilePage />);
    const listener = vi.fn();
    onProfileChange(listener);
    await user.click(screen.getByRole("button", { name: "Clear all my data" }));
    await user.click(screen.getByRole("button", { name: "Yes, clear my data" }));
    expect(window.localStorage.getItem(PROFILE_KEY)).toBeNull();
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
    expect(listener).toHaveBeenCalled();
    expect(router.push).toHaveBeenCalledWith("/welcome");
  });
});

void act;
