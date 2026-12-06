import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskError, askHelper } from "@/lib/api";
import { STATEMENTS } from "@/lib/content";
import { StatementCard } from "../StatementCard";

vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), askHelper: vi.fn() }));
const askMock = vi.mocked(askHelper);
beforeEach(() => {
  askMock.mockReset();
});

const statement = STATEMENTS[1];

function setup(extra: Partial<React.ComponentProps<typeof StatementCard>> = {}) {
  const onAnswer = vi.fn();
  render(<StatementCard statement={statement} current={undefined} onAnswer={onAnswer} {...extra} />);
  return { onAnswer, user: userEvent.setup() };
}

describe("StatementCard", () => {
  it.each([
    ["Strongly disagree", -2],
    ["Disagree", -1],
    ["Neutral", 0],
    ["Agree", 1],
    ["Strongly agree", 2],
  ])("records %s as %i", async (name, value) => {
    const { onAnswer, user } = setup();
    await user.click(screen.getByRole("button", { name }));
    expect(onAnswer).toHaveBeenCalledWith(value);
  });

  it("records Not sure as null, which is different from Neutral", async () => {
    const { onAnswer, user } = setup();
    await user.click(screen.getByRole("button", { name: "Not sure" }));
    expect(onAnswer).toHaveBeenCalledWith(null);
    expect(onAnswer).not.toHaveBeenCalledWith(0);
  });

  it("marks the current answer as pressed and Not sure when null", () => {
    setup({ current: 1 });
    expect(screen.getByRole("button", { name: "Agree" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Not sure" })).toHaveAttribute("aria-pressed", "false");
  });

  it("marks Not sure as pressed when the stored answer is null", () => {
    setup({ current: null });
    expect(screen.getByRole("button", { name: "Not sure" })).toHaveAttribute("aria-pressed", "true");
  });

  it("explains with pre-written text and makes no server call", async () => {
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Explain this question" }));
    const panel = screen.getByTestId("explain-panel");
    expect(panel).toHaveTextContent(statement.plain_text);
    expect(panel).toHaveTextContent(statement.meaning_note);
    expect(askMock).not.toHaveBeenCalled();
  });

  it("limits the question to 300 characters", async () => {
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    expect(screen.getByLabelText(/your question/i)).toHaveAttribute("maxLength", "300");
  });

  it("streams the helper reply and sends the statement id", async () => {
    askMock.mockImplementation(async (_input, onText) => {
      onText("Part");
      onText("Part two");
      return "Part two";
    });
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    await user.type(screen.getByLabelText(/your question/i), "What is TABOR?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByTestId("helper-reply")).toHaveTextContent("Part two");
    expect(askMock.mock.calls[0][0]).toEqual({ statementId: statement.id, question: "What is TABOR?", thread: [] });
  });

  it("sends earlier turns for the same statement, capped at four turns", async () => {
    askMock.mockResolvedValue("reply");
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    for (const q of ["one", "two", "three"]) {
      await user.type(screen.getByLabelText(/your question/i), q);
      await user.click(screen.getByRole("button", { name: "Ask" }));
      await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled());
      await waitFor(() => expect(screen.getByLabelText(/your question/i)).toHaveValue(""));
    }
    const thirdThread = askMock.mock.calls[2][0].thread;
    expect(thirdThread).toHaveLength(4);
    expect(thirdThread[0]).toEqual({ role: "user", text: "one" });
  });

  it("shows the rate limit message", async () => {
    askMock.mockRejectedValue(new AskError("RATE_LIMITED"));
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    await user.type(screen.getByLabelText(/your question/i), "hello");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many questions. Try again later.");
  });

  it("starts a fresh thread when the statement changes", async () => {
    askMock.mockResolvedValue("reply");
    const onAnswer = vi.fn();
    const { rerender } = render(<StatementCard key="a" statement={STATEMENTS[0]} current={undefined} onAnswer={onAnswer} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    await user.type(screen.getByLabelText(/your question/i), "first");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(askMock).toHaveBeenCalledTimes(1));
    rerender(<StatementCard key="b" statement={STATEMENTS[1]} current={undefined} onAnswer={onAnswer} />);
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    await user.type(screen.getByLabelText(/your question/i), "second");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(askMock).toHaveBeenCalledTimes(2));
    expect(askMock.mock.calls[1][0].thread).toEqual([]);
  });

  it("shows Back and Cancel only when handlers are given", () => {
    setup();
    expect(screen.queryByRole("button", { name: "Back" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  });

  it("shows the statement's topic", () => {
    setup();
    expect(screen.getByText("Taxes and state spending")).toHaveClass("topic-chip");
  });
});

describe("StatementCard number keys", () => {
  it.each([
    ["1", -2],
    ["2", -1],
    ["3", 0],
    ["4", 1],
    ["5", 2],
  ])("key %s answers %i when shortcuts are on", async (key, value) => {
    const { onAnswer, user } = setup({ shortcuts: true });
    await user.keyboard(key);
    expect(onAnswer).toHaveBeenCalledWith(value);
  });

  it("shows the key on each stance and a tip when shortcuts are on", () => {
    setup({ shortcuts: true });
    expect(screen.getByRole("button", { name: "Strongly agree" })).toHaveTextContent("5");
    expect(screen.getByText(/press 1 to 5/)).toBeInTheDocument();
  });

  it("ignores number keys when shortcuts are off", async () => {
    const { onAnswer, user } = setup();
    await user.keyboard("3");
    expect(onAnswer).not.toHaveBeenCalled();
    expect(screen.queryByText(/press 1 to 5/)).not.toBeInTheDocument();
  });

  it("ignores number keys typed into the question box", async () => {
    const { onAnswer, user } = setup({ shortcuts: true });
    await user.click(screen.getByRole("button", { name: "Ask a question" }));
    await user.type(screen.getByLabelText("Your question about this statement"), "Is 2 better than 4?");
    expect(onAnswer).not.toHaveBeenCalled();
  });

  it("ignores a held key, so one press answers one statement", () => {
    const { onAnswer } = setup({ shortcuts: true });
    fireEvent.keyDown(window, { key: "3" });
    fireEvent.keyDown(window, { key: "3", repeat: true });
    fireEvent.keyDown(window, { key: "3", repeat: true });
    expect(onAnswer).toHaveBeenCalledTimes(1);
    expect(onAnswer).toHaveBeenCalledWith(0);
  });

  it("ignores other keys and modified number keys", async () => {
    const { onAnswer, user } = setup({ shortcuts: true });
    await user.keyboard("0");
    await user.keyboard("6");
    await user.keyboard("{Control>}3{/Control}");
    expect(onAnswer).not.toHaveBeenCalled();
  });
});
