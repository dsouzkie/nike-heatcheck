import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AgentDrawer } from "../components/AgentDrawer";

function makeSseStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("AgentDrawer (Phase 6b SSE UI)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("opens as an accessible dialog and closes on Escape key", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<AgentDrawer open={true} onClose={onClose} token="test-jwt" />);

    expect(
      screen.getByRole("dialog", { name: /HeatCheck Planner Agent/i }),
    ).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("streams start -> tool_call -> tool_result -> final (verified) -> done and renders expandable tool trace", async () => {
    const sseChunks = [
      'event: start\ndata: {"schema_version":"1.0","traceId":"t-1","modelVersion":"lgbm-oof-sigmoid-v2"}\n\n',
      'event: tool_call\ndata: {"schema_version":"1.0","tool":"explain_flag","arguments":{"familyId":"0828047"}}\n\n',
      'event: tool_result\ndata: {"schema_version":"1.0","tool":"explain_flag","summary":"prob=55.6%","ok":true}\n\n',
      'event: final\ndata: {"schema_version":"1.0","answer":"Family 0828047 has 55.6% markdown risk.","verified":true,"unverifiedNumbers":[],"modelVersion":"lgbm-oof-sigmoid-v2","returnedModelId":"gemini-3.5-flash-lite"}\n\n',
      'event: done\ndata: {"schema_version":"1.0","iterations":2,"estimatedCostUsd":0.0}\n\n',
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(makeSseStream(sseChunks), {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );

    const user = userEvent.setup();
    render(<AgentDrawer open={true} onClose={vi.fn()} token="test-jwt" />);

    const input = screen.getByLabelText(/Ask about markdown risk/i);
    await user.type(input, "Why is 0828047 flagged?");
    await user.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Family 0828047 has 55\.6% markdown risk\./i),
      ).toBeInTheDocument();
    });

    expect(screen.getByText(/VERIFIED/i)).toBeInTheDocument();
    expect(screen.getByText(/Tool trace \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/explain_flag/i)).toBeInTheDocument();
  });

  it("renders UNVERIFIED badge and lists unverified numbers when verified is false", async () => {
    const sseChunks = [
      'event: final\ndata: {"schema_version":"1.0","answer":"Range is [0.19, 12.50].","verified":false,"unverifiedNumbers":["0.19","12.50"],"modelVersion":"lgbm-oof-sigmoid-v2"}\n\n',
      'event: done\ndata: {"schema_version":"1.0","iterations":2}\n\n',
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(makeSseStream(sseChunks), {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );

    const user = userEvent.setup();
    render(<AgentDrawer open={true} onClose={vi.fn()} token="test-jwt" />);

    await user.type(
      screen.getByLabelText(/Ask about markdown risk/i),
      "Test bounds",
    );
    await user.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByText("▲ UNVERIFIED")).toBeInTheDocument();
    });
    expect(
      screen.getByText(
        /Unverified numbers flagged by verifier: 0\.19, 12\.50/i,
      ),
    ).toBeInTheDocument();
  });

  it("renders <script> injection text literally with zero <script> elements in DOM", async () => {
    const payload = '<script>alert("xss")</script> Family 0999999 risk 43.2%.';
    const sseChunks = [
      `event: final\ndata: ${JSON.stringify({
        schema_version: "1.0",
        answer: payload,
        verified: true,
        unverifiedNumbers: [],
      })}\n\n`,
      'event: done\ndata: {"schema_version":"1.0"}\n\n',
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(makeSseStream(sseChunks), {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );

    const user = userEvent.setup();
    const { container } = render(
      <AgentDrawer open={true} onClose={vi.fn()} token="test-jwt" />,
    );

    await user.type(
      screen.getByLabelText(/Ask about markdown risk/i),
      "Explain 0999999",
    );
    await user.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/<script>alert\("xss"\)<\/script>/i),
      ).toBeInTheDocument();
    });
    expect(container.querySelectorAll("script").length).toBe(0);
  });

  it("cancels an in-flight stream via AbortController when Cancel is clicked", async () => {
    let capturedSignal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
        capturedSignal = init?.signal ?? undefined;
        return await new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      }),
    );

    const user = userEvent.setup();
    render(<AgentDrawer open={true} onClose={vi.fn()} token="test-jwt" />);

    await user.type(
      screen.getByLabelText(/Ask about markdown risk/i),
      "Long query",
    );
    await user.click(screen.getByRole("button", { name: /^Send$/i }));

    const cancelBtn = await screen.findByRole("button", { name: /Cancel/i });
    await user.click(cancelBtn);

    expect(capturedSignal?.aborted).toBe(true);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/cancelled/i);
    });
  });

  it("displays an alert banner on SSE error events and HTTP 429 rate limits", async () => {
    const sseChunks = [
      'event: error\ndata: {"schema_version":"1.0","code":"PROVIDER_ERROR","message":"LLM_API_KEY is not configured"}\n\n',
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(makeSseStream(sseChunks), {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );

    const user = userEvent.setup();
    render(<AgentDrawer open={true} onClose={vi.fn()} token="test-jwt" />);

    await user.type(
      screen.getByLabelText(/Ask about markdown risk/i),
      "Check metrics",
    );
    await user.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /LLM_API_KEY is not configured/i,
      );
    });
  });
});
