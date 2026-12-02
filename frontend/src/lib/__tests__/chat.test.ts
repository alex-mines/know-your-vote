import { describe, expect, it, vi } from "vitest";
import {
  CHAT_MESSAGES,
  ChatError,
  MAX_THREAD_TURNS,
  MAX_TURN_CHARS,
  answerParts,
  leanLabel,
  parseSse,
  streamChat,
  trimThread,
  type ChatTurn,
} from "../chat";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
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
    { status: 200, headers: { "content-type": "text/event-stream" } },
  );
}

const SOURCE = {
  id: "s3",
  url: "https://coloradosun.com/a",
  title: "Voter guide",
  outlet: "The Colorado Sun",
  domain: "coloradosun.com",
  kind: "news",
  lean: "lean_left",
  lean_provenance: "AllSides, checked 2026-11-12",
  lean_url: null,
  published_at: "2026-10-21",
  retrieved_at: "2026-11-28",
};
const SOURCES = { sources: [SOURCE], citations: [{ source_id: "s3", quote: "a quote", verified: true }], unverified_markers: [] };

describe("parseSse", () => {
  it("splits complete events and keeps the unfinished rest", () => {
    const { events, rest } = parseSse(`${sse("status", { state: "answering" })}event: delta\ndata: {"te`);
    expect(events).toEqual([{ event: "status", data: '{"state":"answering"}' }]);
    expect(rest).toBe('event: delta\ndata: {"te');
  });

  it("accepts CRLF line ends, skips comments and joins multi-line data", () => {
    const { events } = parseSse(": keep-alive\r\n\r\nevent: delta\r\ndata: a\r\ndata: b\r\n\r\n");
    expect(events).toEqual([{ event: "delta", data: "a\nb" }]);
  });
});

describe("trimThread", () => {
  const turns = (n: number): ChatTurn[] =>
    Array.from({ length: n }, (_, i) => ({ role: i % 2 === 0 ? "user" : "assistant", text: `t${i}` }));

  it("keeps the most recent whole exchanges within the limit, starting with a question", () => {
    const trimmed = trimThread(turns(10));
    expect(trimmed).toHaveLength(MAX_THREAD_TURNS);
    expect(trimmed[0]).toEqual({ role: "user", text: "t4" });
    expect(trimmed.at(-1)).toEqual({ role: "assistant", text: "t9" });
  });

  it("drops a question that has no answer", () => {
    expect(trimThread(turns(3))).toEqual(turns(2));
  });

  it("sends earlier answers without markers and cut to the backend's per-turn limit", () => {
    const long = `${"word ".repeat(600)}[s1] end [s12].`; // over 3,000 characters with markers
    const [question, answer] = trimThread([
      { role: "user", text: "Tell me more" },
      { role: "assistant", text: long },
    ]);
    expect(question).toEqual({ role: "user", text: "Tell me more" });
    expect(answer.text.length).toBeLessThanOrEqual(MAX_TURN_CHARS);
    expect(answer.text).not.toMatch(/\[s\d+\]/);
    expect(answer.text.endsWith("…")).toBe(true);
    expect(trimThread([{ role: "user", text: "Q" }, { role: "assistant", text: "Short [s3]." }])[1].text).toBe("Short.");
  });

  it("keeps an answer that is only markers rather than sending an empty turn", () => {
    expect(trimThread([{ role: "user", text: "Q" }, { role: "assistant", text: "[s1]" }])[1].text).toBe("[s1]");
  });
});

describe("streamChat", () => {
  it("posts only the contest, question and thread, and streams text with markers", async () => {
    const fetcher = vi.fn().mockResolvedValue(
      streamed([
        sse("status", { state: "answering" }),
        sse("delta", { text: "It sets a graduated " }),
        // an event split across chunks
        'event: delta\ndata: {"text": "income tax',
        ' [s3]."}\n\n',
        sse("sources", SOURCES),
        sse("done", {}),
      ]),
    );
    const onStatus = vi.fn();
    const onText = vi.fn();
    const onSources = vi.fn();
    const thread: ChatTurn[] = [
      { role: "user", text: "Q1" },
      { role: "assistant", text: "A1 [s1]" },
    ];
    const answer = await streamChat(
      { contestId: "co-2026-amendment-87", question: "What does it do?", thread },
      { onStatus, onText, onSources },
      { fetcher },
    );
    expect(answer).toEqual({ text: "It sets a graduated income tax [s3].", sources: SOURCES });
    expect(onStatus).toHaveBeenCalledWith("answering");
    expect(onText).toHaveBeenLastCalledWith("It sets a graduated income tax [s3].");
    expect(onSources).toHaveBeenCalledWith(SOURCES);

    const [url, init] = fetcher.mock.calls[0];
    expect(url).toBe("/api/chat");
    expect(JSON.parse(init.body)).toEqual({
      contest_id: "co-2026-amendment-87",
      question: "What does it do?",
      thread: [thread[0], { role: "assistant", text: "A1" }],
    });
  });

  it("throws the stream's error code and keeps the partial text", async () => {
    const fetcher = vi.fn().mockResolvedValue(
      streamed([sse("delta", { text: "Partial answer" }), sse("error", { code: "MODEL_ERROR" })]),
    );
    const error = await streamChat({ contestId: "c", question: "q", thread: [] }, {}, { fetcher }).catch((e) => e);
    expect(error).toBeInstanceOf(ChatError);
    expect(error).toMatchObject({ code: "MODEL_ERROR", partial: "Partial answer", message: CHAT_MESSAGES.MODEL_ERROR });
  });

  it("treats a stream that ends without done or error as a failure", async () => {
    const fetcher = vi.fn().mockResolvedValue(streamed([sse("delta", { text: "Cut" })]));
    await expect(streamChat({ contestId: "c", question: "q", thread: [] }, {}, { fetcher })).rejects.toMatchObject({
      code: "CHAT_FAILED",
      partial: "Cut",
    });
  });

  it.each([
    [404, { detail: { code: "UNKNOWN_CONTEST" } }, "UNKNOWN_CONTEST"],
    [429, { detail: { code: "RATE_LIMITED" } }, "RATE_LIMITED"],
    [502, { detail: { code: "CHAT_UNAVAILABLE" } }, "CHAT_UNAVAILABLE"],
    [422, { detail: [{ msg: "too long" }] }, "BAD_REQUEST"],
    [500, "oops", "CHAT_FAILED"],
  ])("maps HTTP %s to %s", async (status, body, code) => {
    const fetcher = vi.fn().mockResolvedValue(json(status, body));
    await expect(streamChat({ contestId: "c", question: "q", thread: [] }, {}, { fetcher })).rejects.toMatchObject({ code });
  });

  it("maps a network failure to NETWORK_ERROR", async () => {
    const fetcher = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(streamChat({ contestId: "c", question: "q", thread: [] }, {}, { fetcher })).rejects.toMatchObject({
      code: "NETWORK_ERROR",
    });
  });
});

describe("answerParts", () => {
  it("splits text and markers, including adjacent markers", () => {
    expect(answerParts("A [s1][s12]. B")).toEqual([
      { kind: "text", text: "A ", bold: false },
      { kind: "marker", sourceId: "s1" },
      { kind: "marker", sourceId: "s12" },
      { kind: "text", text: ". B", bold: false },
    ]);
  });

  it("leaves other brackets as text", () => {
    expect(answerParts("[note] and [s]")).toEqual([{ kind: "text", text: "[note] and [s]", bold: false }]);
  });

  it("turns **bold** into bold text without asterisks, and keeps an unclosed ** while streaming", () => {
    expect(answerParts("**Gabe Evans (Republican)** voted [s3]. **Manny**")).toEqual([
      { kind: "text", text: "Gabe Evans (Republican)", bold: true },
      { kind: "text", text: " voted ", bold: false },
      { kind: "marker", sourceId: "s3" },
      { kind: "text", text: ". ", bold: false },
      { kind: "text", text: "Manny", bold: true },
    ]);
    expect(answerParts("**Manny Rut")).toEqual([{ kind: "text", text: "**Manny Rut", bold: false }]);
  });
});

describe("leanLabel", () => {
  it("labels AllSides ratings and never calls an unrated source center", () => {
    expect(leanLabel({ lean: "lean_left", lean_provenance: "AllSides, checked 2026-11-12" })).toBe("Lean left (AllSides)");
    expect(leanLabel({ lean: "center", lean_provenance: "AllSides, checked 2026-11-12" })).toBe("Center (AllSides)");
    expect(leanLabel({ lean: "unrated", lean_provenance: "none" })).toBe("Not rated");
    expect(leanLabel({ lean: "lean_left", lean_provenance: "none" })).toBe("Not rated");
  });
});
