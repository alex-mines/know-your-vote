import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ALLSIDES_ATTRIBUTION } from "@/lib/chat";
import { ChatPanel, cleanQuote, sourceQuotes } from "../ChatPanel";

const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function streamed(chunks: string[]) {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream({
      start(controller) {
        chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
        controller.close();
      },
    }),
    { status: 200 },
  );
}

/** A stream the test feeds by hand, to check what the panel shows while an answer is still arriving. */
function manualStream() {
  const encoder = new TextEncoder();
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const response = new Response(new ReadableStream({ start: (c) => void (controller = c) }), { status: 200 });
  return {
    response,
    send: (chunk: string) => controller.enqueue(encoder.encode(chunk)),
    close: () => controller.close(),
  };
}

const source = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  url: `https://example.com/${id}`,
  title: `Title ${id}`,
  outlet: "The Colorado Sun",
  domain: "example.com",
  kind: "news",
  lean: "lean_left",
  lean_provenance: "AllSides, checked 2026-11-12",
  lean_url: null,
  published_at: "2026-10-21T00:00:00Z",
  retrieved_at: "2026-11-28",
  ...over,
});

const ANSWER = [
  sse("status", { state: "answering" }),
  sse("delta", { text: "It replaces the flat rate [s1] with brackets [s2]." }),
  sse("sources", {
    sources: [source("s1", { kind: "official", lean: "unrated", lean_provenance: "none", outlet: "Blue Book" }), source("s2")],
    citations: [
      { source_id: "s1", quote: "a graduated income tax", verified: true },
      { source_id: "s2", quote: "new brackets", verified: false },
    ],
    unverified_markers: ["s2"],
  }),
  sse("done", {}),
];

function setup(fetcher: ReturnType<typeof vi.fn>, contestId = "co-2026-amendment-87") {
  const user = userEvent.setup();
  const view = render(<ChatPanel contestId={contestId} contestTitle="Amendment 87" fetcher={fetcher as typeof fetch} />);
  return { user, ...view };
}

async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByLabelText("Your question"), text);
  await user.click(screen.getByRole("button", { name: "Ask" }));
}

describe("ChatPanel", () => {
  it("says the chat does not see the survey, never recommends a vote, and may use web search", () => {
    setup(vi.fn());
    expect(screen.getByRole("heading", { name: "Ask about Amendment 87" })).toBeInTheDocument();
    expect(screen.getByText(/does not see your survey answers and never recommends how to vote/)).toBeInTheDocument();
    expect(screen.getByText(/may be sent to a web search service/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
  });

  it("shows the answer with markers linked to its sources, quotes, lean labels and the AllSides attribution", async () => {
    const fetcher = vi.fn().mockResolvedValue(streamed(ANSWER));
    const { user } = setup(fetcher);
    await ask(user, "What does it do?");

    expect(await screen.findByText(/It replaces the flat rate/)).toBeInTheDocument();
    expect(screen.getByText("You asked:").parentElement).toHaveTextContent("What does it do?");
    expect(screen.getByRole("link", { name: "Source s1" })).toHaveAttribute("href", "#chat-0-s1");
    expect(screen.getByRole("link", { name: "Title s2" })).toHaveAttribute("href", "https://example.com/s2");
    expect(screen.getByText(/Blue Book · Official · Not rated · 2026-10-21/)).toBeInTheDocument();
    expect(screen.getByText(/Lean left \(AllSides\)/)).toHaveTextContent("Not verified");
    expect(screen.getByText("a graduated income tax")).toBeInTheDocument();
    expect(screen.getByText(new RegExp(ALLSIDES_ATTRIBUTION.slice(0, 40)))).toBeInTheDocument();
    expect(screen.getByLabelText("Your question")).toHaveValue("");
  });

  it("shows the status and partial text while the answer streams, and disables Ask", async () => {
    const stream = manualStream();
    const { user } = setup(vi.fn().mockResolvedValue(stream.response));
    await ask(user, "Will it raise my taxes?");

    expect(await screen.findByRole("status")).toHaveTextContent("Sending your question...");
    stream.send(sse("status", { state: "searching" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Searching the web...");
    stream.send(sse("status", { state: "answering" }) + sse("delta", { text: "So far" }));
    expect(await screen.findByText("So far")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Answering..." })).toBeDisabled();

    stream.send(sse("done", {}));
    stream.close();
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  });

  it("sends finished exchanges as the thread and leaves out failed ones", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(streamed(ANSWER))
      .mockResolvedValueOnce(streamed([sse("error", { code: "MODEL_REFUSED" })]))
      .mockResolvedValueOnce(streamed([sse("delta", { text: "Third." }), sse("done", {})]));
    const { user } = setup(fetcher);
    await ask(user, "First?");
    await screen.findByText(/It replaces the flat rate/);
    await ask(user, "Second?");
    expect(await screen.findByRole("alert")).toHaveTextContent("could not answer this question");
    await ask(user, "Third?");
    await screen.findByText("Third.");

    const third = JSON.parse(fetcher.mock.calls[2][1].body);
    expect(third.thread).toEqual([
      { role: "user", text: "First?" },
      { role: "assistant", text: "It replaces the flat rate with brackets." },
    ]);
    expect(Object.keys(third).sort()).toEqual(["contest_id", "question", "thread"]);
  });

  it("keeps partial text when the answer stops early", async () => {
    const { user } = setup(
      vi.fn().mockResolvedValue(streamed([sse("delta", { text: "Half an answer" }), sse("error", { code: "MODEL_ERROR" })])),
    );
    await ask(user, "Q?");
    expect(await screen.findByText("Half an answer")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("The answer stopped early.");
  });

  it("shows request errors such as the rate limit", async () => {
    const { user } = setup(vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: "RATE_LIMITED" } }), { status: 429 })));
    await ask(user, "Q?");
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many questions");
  });

  it("starts a new conversation when the contest changes", async () => {
    const fetcher = vi.fn().mockResolvedValue(streamed(ANSWER));
    const { user, rerender } = setup(fetcher);
    await ask(user, "First?");
    await screen.findByText(/It replaces the flat rate/);

    rerender(<ChatPanel contestId="co-2026-proposition-nn" contestTitle="Proposition NN" fetcher={fetcher as typeof fetch} />);
    expect(screen.queryByText(/It replaces the flat rate/)).not.toBeInTheDocument();
    fetcher.mockResolvedValue(streamed([sse("delta", { text: "NN answer." }), sse("done", {})]));
    await ask(user, "What is NN?");
    await screen.findByText("NN answer.");
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toMatchObject({ contest_id: "co-2026-proposition-nn", thread: [] });
  });

  it("shows quotes without doubled quotation marks or edge spaces", () => {
    expect(cleanQuote('“"Those are the same programs.  ')).toBe("Those are the same programs.");
    expect(cleanQuote("plain text")).toBe("plain text");
  });

  it("shows a passage cited twice only once under its source", () => {
    const cite = (source_id: string, quote: string, verified: boolean) => ({ source_id, quote, verified });
    expect(
      sourceQuotes(
        [
          cite("s2", "| $50,001-$100,000 | $1,877 |", false),
          cite("s1", "another source", true),
          cite("s2", ' "| $50,001-$100,000 | $1,877 |" ', true),
          cite("s2", "a second passage", true),
        ],
        "s2",
      ),
    ).toEqual([
      { quote: "| $50,001-$100,000 | $1,877 |", verified: true },
      { quote: "a second passage", verified: true },
    ]);
  });

  it("keeps follow-ups working after an answer longer than the backend's per-turn limit", async () => {
    const long = "A very long answer. ".repeat(150); // 3,000 characters
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(streamed([sse("delta", { text: long }), sse("done", {})]))
      .mockResolvedValueOnce(streamed([sse("delta", { text: "Follow-up answer." }), sse("done", {})]));
    const { user } = setup(fetcher);
    await ask(user, "Tell me everything.");
    await screen.findByText(/A very long answer/);
    await ask(user, "And then?");
    await screen.findByText("Follow-up answer.");
    const [, answer] = JSON.parse(fetcher.mock.calls[1][1].body).thread;
    expect(answer.text.length).toBeLessThanOrEqual(2000);
  });
});
