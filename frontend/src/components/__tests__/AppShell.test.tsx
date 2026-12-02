import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LOCATION, allConservative } from "@/lib/__tests__/helpers";
import { PROFILE_KEY, saveProfile } from "@/lib/profileStore";
import { buildProfile } from "@/lib/scoring";
import { nav, resetNav, router } from "./navMock";
import { AppShell } from "../AppShell";

vi.mock("next/navigation", async () => (await import("./navMock")).navigationModule);

const complete = () => saveProfile(buildProfile({ answers: allConservative(), context: { first_time_colorado_voter: null }, tiers: {}, location: LOCATION }));
const page = () => render(<AppShell><p>page content</p></AppShell>);

beforeEach(() => resetNav("/"));

describe("AppShell route guard", () => {
  it("redirects a profile page visit to welcome when there is no profile and hides the page", async () => {
    nav.pathname = "/profile";
    page();
    await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/welcome"));
    expect(screen.queryByText("page content")).not.toBeInTheDocument();
  });

  it("redirects other routes to welcome when there is no profile", async () => {
    nav.pathname = "/ballot";
    page();
    await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/welcome"));
  });

  it("shows the survey at root and welcome without a profile and does not redirect", async () => {
    page();
    expect(await screen.findByText("page content")).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
    expect(screen.queryByRole("navigation", { name: "Main" })).not.toBeInTheDocument();
  });

  it("sends root to the ballot when the profile is complete", async () => {
    complete();
    page();
    await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/ballot"));
    expect(screen.queryByText("page content")).not.toBeInTheDocument();
  });

  it("allows welcome for a complete profile so the survey can be redone", async () => {
    complete();
    nav.pathname = "/welcome";
    page();
    expect(await screen.findByText("page content")).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows navigation links once a profile exists", async () => {
    complete();
    nav.pathname = "/profile";
    page();
    expect(await screen.findByRole("link", { name: "Profile" })).toHaveAttribute("href", "/profile");
    expect(screen.getByRole("link", { name: "Ballot" })).toHaveAttribute("href", "/ballot");
    expect(screen.getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/dashboard");
  });

  it("treats corrupt storage as no profile without crashing", async () => {
    window.localStorage.setItem(PROFILE_KEY, "{bad");
    nav.pathname = "/profile";
    page();
    await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/welcome"));
  });

  it("blocks the app with a message when browser storage is unavailable", async () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    page();
    expect(await screen.findByRole("alert")).toHaveTextContent(/storage is blocked or full/i);
    expect(screen.queryByText("page content")).not.toBeInTheDocument();
    spy.mockRestore();
  });
});
