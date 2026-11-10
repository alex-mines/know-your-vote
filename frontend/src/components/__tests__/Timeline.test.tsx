import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { columnsToTiers, type TimelineState } from "@/lib/timeline";
import { Timeline } from "../Timeline";

let latest: TimelineState;

function Harness({ initial }: { initial: TimelineState }) {
  const [state, setState] = useState(initial);
  latest = state;
  return <Timeline state={state} onChange={(next) => { latest = next; setState(next); }} />;
}

const start = (columns: string[][], tray: string[]) => render(<Harness initial={{ columns, tray }} />);

describe("Timeline", () => {
  it("shows the end labels and no numbers", () => {
    start([["guns"]], ["abortion"]);
    expect(screen.getByText("Most important")).toBeInTheDocument();
    expect(screen.getByText("Least important")).toBeInTheDocument();
    expect(screen.getByTestId("track").textContent).not.toMatch(/\d/);
  });

  it("places a tray card at the end with the Place button", async () => {
    const user = userEvent.setup();
    start([["guns"]], ["abortion"]);
    await user.click(screen.getByRole("button", { name: "Place Abortion access at the end of the track" }));
    expect(latest).toEqual({ columns: [["guns"], ["abortion"]], tray: [] });
  });

  it("moves a focused card with the arrow keys", async () => {
    const user = userEvent.setup();
    start([["guns"], ["abortion"]], []);
    screen.getByRole("button", { name: "Gun policy, tier 1 of 2" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(latest.columns).toEqual([["abortion"], ["guns"]]);
    expect(screen.getByRole("button", { name: "Gun policy, tier 2 of 2" })).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(latest.columns).toEqual([["guns"], ["abortion"]]);
  });

  it("ignores arrow keys on tray cards", async () => {
    const user = userEvent.setup();
    start([["guns"]], ["abortion"]);
    screen.getByRole("button", { name: "Abortion access, not placed" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(latest).toEqual({ columns: [["guns"]], tray: ["abortion"] });
  });

  it("groups with the neighbor to make a tie and exposes the tie in the tier label", async () => {
    const user = userEvent.setup();
    start([["guns"], ["abortion"]], []);
    await user.click(screen.getByRole("button", { name: "Group Abortion access with earlier tier" }));
    expect(latest.columns).toEqual([["guns", "abortion"]]);
    expect(columnsToTiers(latest.columns)).toEqual({ guns: 1, abortion: 1 });
    expect(screen.getByRole("button", { name: "Abortion access, tier 1 of 1" })).toBeInTheDocument();
  });

  it("removes a card from the track back to the tray", async () => {
    const user = userEvent.setup();
    start([["guns"], ["abortion"]], []);
    await user.click(screen.getByRole("button", { name: "Remove Gun policy from the track" }));
    expect(latest).toEqual({ columns: [["abortion"]], tray: ["guns"] });
  });

  it("supports drag and drop onto an existing column to tie", () => {
    start([["guns"]], ["abortion"]);
    fireEvent.dragStart(screen.getByRole("button", { name: "Abortion access, not placed" }));
    fireEvent.dragOver(screen.getByTestId("column-0"));
    fireEvent.drop(screen.getByTestId("column-0"));
    expect(latest.columns).toEqual([["guns", "abortion"]]);
    expect(latest.tray).toEqual([]);
  });

  it("supports drag and drop into a gap to create a new tier", () => {
    start([["guns"], ["education"]], ["abortion"]);
    fireEvent.dragStart(screen.getByRole("button", { name: "Abortion access, not placed" }));
    fireEvent.drop(screen.getByTestId("gap-1"));
    expect(latest.columns).toEqual([["guns"], ["abortion"], ["education"]]);
  });

  it("highlights drop targets during drag over", () => {
    start([["guns"]], ["abortion"]);
    fireEvent.dragStart(screen.getByRole("button", { name: "Abortion access, not placed" }));
    fireEvent.dragOver(screen.getByTestId("gap-0"));
    expect(screen.getByTestId("gap-0")).toHaveClass("over");
  });

  it("lists tray cards separately from the track", () => {
    start([["guns"]], ["abortion"]);
    expect(within(screen.getByTestId("tray")).getByText("Abortion access")).toBeInTheDocument();
    expect(within(screen.getByTestId("track")).getByText("Gun policy")).toBeInTheDocument();
  });
});
