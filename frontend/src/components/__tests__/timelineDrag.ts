import { fireEvent, screen } from "@testing-library/react";

export function dragCard(topicId: string, targetTestId: string) {
  fireEvent.dragStart(screen.getByTestId(`card-${topicId}`));
  fireEvent.dragOver(screen.getByTestId(targetTestId));
  fireEvent.drop(screen.getByTestId(targetTestId));
}

function lastGapId(): string {
  const gaps = screen.getAllByTestId(/^gap-\d+$/);
  return gaps[gaps.length - 1].getAttribute("data-testid")!;
}

export function placeAtEnd(topicId: string) {
  dragCard(topicId, lastGapId());
}

export function placeAllFromTray() {
  for (;;) {
    const card = screen.getByTestId("tray").querySelector<HTMLElement>("[data-testid^='card-']");
    if (!card) return;
    placeAtEnd(card.getAttribute("data-testid")!.replace("card-", ""));
  }
}
