import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { TimelineState } from "@/lib/timeline";
import { Timeline } from "../Timeline";
import { dragCard } from "./timelineDrag";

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

  it("has no buttons at all and every topic is a draggable card", () => {
    start([["guns"], ["education"]], ["abortion"]);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    for (const id of ["guns", "education", "abortion"]) {
      expect(screen.getByTestId(`card-${id}`)).toHaveAttribute("draggable", "true");
    }
  });

  it("ignores keyboard input on cards", () => {
    start([["guns"], ["abortion"]], ["education"]);
    for (const key of ["Enter", "ArrowRight", "ArrowLeft", "Delete"]) {
      fireEvent.keyDown(screen.getByTestId("card-guns"), { key });
      fireEvent.keyDown(screen.getByTestId("card-education"), { key });
    }
    expect(latest).toEqual({ columns: [["guns"], ["abortion"]], tray: ["education"] });
  });

  it("drops onto an existing column to tie", () => {
    start([["guns"]], ["abortion"]);
    dragCard("abortion", "column-0");
    expect(latest.columns).toEqual([["guns", "abortion"]]);
    expect(latest.tray).toEqual([]);
  });

  it("drops into a gap to create a new tier", () => {
    start([["guns"], ["education"]], ["abortion"]);
    dragCard("abortion", "gap-1");
    expect(latest.columns).toEqual([["guns"], ["abortion"], ["education"]]);
  });

  it("moves a placed card to another column", () => {
    start([["guns"], ["abortion"]], []);
    dragCard("guns", "column-1");
    expect(latest.columns).toEqual([["abortion", "guns"]]);
  });

  it("drags a placed card back to the tray to make it not placed", () => {
    start([["guns"], ["abortion"]], []);
    fireEvent.dragStart(screen.getByTestId("card-guns"));
    fireEvent.dragOver(screen.getByTestId("tray"));
    expect(screen.getByTestId("tray")).toHaveClass("over");
    fireEvent.drop(screen.getByTestId("tray"));
    expect(latest).toEqual({ columns: [["abortion"]], tray: ["guns"] });
  });

  it("highlights drop targets during drag over", () => {
    start([["guns"]], ["abortion"]);
    fireEvent.dragStart(screen.getByTestId("card-abortion"));
    fireEvent.dragOver(screen.getByTestId("gap-0"));
    expect(screen.getByTestId("gap-0")).toHaveClass("over");
  });

  it("shows an end slot that invites the first drop, then a new column", () => {
    start([], ["guns"]);
    expect(screen.getByTestId("gap-0")).toHaveTextContent("Drag an issue here");
    dragCard("guns", "gap-0");
    expect(screen.getByTestId("gap-1")).toHaveTextContent("New row");
    expect(screen.getByTestId("gap-0").textContent).toBe("");
  });

  it("shows a tie slot in every column", () => {
    start([["guns"], ["abortion"]], []);
    expect(screen.getByTestId("column-0")).toHaveTextContent("Drop here to tie");
    expect(screen.getByTestId("column-1")).toHaveTextContent("Drop here to tie");
  });

  it("marks the timeline and the source card while a drag is active", () => {
    const { container } = start([["guns"]], ["abortion"]);
    const timeline = container.querySelector(".timeline")!;
    fireEvent.dragStart(screen.getByTestId("card-abortion"));
    expect(timeline).toHaveClass("dragging");
    expect(screen.getByTestId("card-abortion")).toHaveClass("is-dragging");
    fireEvent.dragEnd(screen.getByTestId("card-abortion"));
    expect(timeline).not.toHaveClass("dragging");
    expect(screen.getByTestId("card-abortion")).not.toHaveClass("is-dragging");
  });

  it("lists tray cards separately from the track", () => {
    start([["guns"]], ["abortion"]);
    expect(within(screen.getByTestId("tray")).getByText("Abortion access")).toBeInTheDocument();
    expect(within(screen.getByTestId("track")).getByText("Gun policy")).toBeInTheDocument();
  });
});

describe("Timeline row dragging", () => {
  const dragRow = (index: number, targetTestId: string) => {
    fireEvent.dragStart(screen.getByTestId(`row-handle-${index}`));
    fireEvent.dragOver(screen.getByTestId(targetTestId));
    fireEvent.drop(screen.getByTestId(targetTestId));
  };

  it("gives every row a draggable handle", () => {
    start([["guns"], ["abortion"]], []);
    expect(screen.getByTestId("row-handle-0")).toHaveAttribute("draggable", "true");
    expect(screen.getByTestId("row-handle-1")).toHaveAttribute("draggable", "true");
  });

  it("moves a whole row into a gap", () => {
    start([["guns", "abortion"], ["education"], ["healthcare"]], []);
    dragRow(0, "gap-2");
    expect(latest.columns).toEqual([["education"], ["guns", "abortion"], ["healthcare"]]);
  });

  it("swaps two rows when a row is dropped on another row", () => {
    start([["guns", "abortion"], ["education"], ["healthcare"]], []);
    dragRow(2, "column-0");
    expect(latest.columns).toEqual([["healthcare"], ["education"], ["guns", "abortion"]]);
  });

  it("ignores a row dropped on the tray", () => {
    start([["guns"], ["abortion"]], ["education"]);
    fireEvent.dragStart(screen.getByTestId("row-handle-0"));
    fireEvent.dragOver(screen.getByTestId("tray"));
    expect(screen.getByTestId("tray")).not.toHaveClass("over");
    fireEvent.drop(screen.getByTestId("tray"));
    expect(latest).toEqual({ columns: [["guns"], ["abortion"]], tray: ["education"] });
  });

  it("marks the dragged row and hides tie slots while a row is dragged", () => {
    const { container } = start([["guns"], ["abortion"]], []);
    fireEvent.dragStart(screen.getByTestId("row-handle-1"));
    expect(container.querySelector(".timeline")).toHaveClass("dragging-row");
    expect(screen.getByTestId("column-1")).toHaveClass("is-dragging");
    fireEvent.dragEnd(screen.getByTestId("row-handle-1"));
    expect(container.querySelector(".timeline")).not.toHaveClass("dragging-row");
  });
});

describe("Timeline feedback text", () => {
  const feedback = () => screen.getByTestId("timeline-feedback").textContent;

  it("is empty before anything is placed except the not-sure line", () => {
    start([], ["guns", "abortion"]);
    expect(feedback()).toBe("You are not sure how important Abortion access and Gun policy are.");
  });

  it("updates as the user drags, saying most and least important", () => {
    start([], ["guns", "abortion", "education"]);
    dragCard("guns", "gap-0");
    expect(feedback()).toContain("You place Gun policy as your most important issue.");
    expect(feedback()).not.toContain("least important");
    dragCard("education", "gap-1");
    expect(feedback()).toContain("You place Public education as your least important issue.");
    dragCard("abortion", "column-0");
    expect(feedback()).toContain("You place Abortion access and Gun policy as your most important issues.");
    expect(feedback()).not.toContain("not sure");
  });

  it("drops the not-sure line once the tray is empty", () => {
    start([], ["guns"]);
    dragCard("guns", "gap-0");
    expect(feedback()).not.toContain("not sure");
  });

  it("is announced politely to screen readers", () => {
    start([], ["guns"]);
    expect(screen.getByTestId("timeline-feedback")).toHaveAttribute("aria-live", "polite");
  });
});
