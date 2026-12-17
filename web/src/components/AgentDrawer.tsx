import React, { useEffect, useRef, useState } from "react";
import {
  MAX_AGENT_QUESTION_CHARS,
  normalizeFinalPayload,
  streamAgentChat,
} from "../api/agentClient";
import { PillButton } from "./PillButton";

interface ToolTraceEntry {
  tool: string;
  arguments?: Record<string, unknown>;
  summary?: string;
  ok?: boolean;
}

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  text: string;
  verified?: boolean;
  unverifiedNumbers?: string[];
  modelVersion?: string;
  returnedModelId?: string;
  tools?: ToolTraceEntry[];
  latencyMs?: number;
}

interface AgentDrawerProps {
  open: boolean;
  onClose: () => void;
  token: string;
}

const STARTER_PROMPTS = [
  "List top flagged families for the latest week",
  "Why is product family 0828047 flagged?",
  "Show model backtest metrics and drift status",
];

/**
 * Global slide-over SSE chat drawer for HeatCheck Planner Agent (Phase 6b, ADR-0022).
 * Renders all assistant text strictly as plain text (zero HTML execution / XSS-safe).
 */
export function AgentDrawer({ open, onClose, token }: AgentDrawerProps) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [activeTools, setActiveTools] = useState<ToolTraceEntry[]>([]);
  const [statusLine, setStatusLine] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        abortRef.current?.abort();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    inputRef.current?.focus();
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  if (!open) return null;

  const handleCancel = () => {
    abortRef.current?.abort();
  };

  const submitQuestion = async (rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!q || streaming) return;

    const priorUserHistory = turns
      .filter((t) => t.role === "user")
      .map((t) => t.text);

    const userTurn: ChatTurn = {
      id: `u-${Date.now()}`,
      role: "user",
      text: q,
    };
    setTurns((prev) => [...prev, userTurn]);
    setQuestion("");
    setErrorMsg(null);
    setActiveTools([]);
    setStatusLine("Running read-only tools and verifying numeric grounding…");
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;
    const t0 = performance.now();
    const collectedTools: ToolTraceEntry[] = [];
    let receivedFinal = false;

    try {
      await streamAgentChat({
        question: q,
        userHistory: priorUserHistory,
        token,
        signal: controller.signal,
        onEvent: (evt) => {
          if (evt.type === "start") {
            setStatusLine("Connected — awaiting tool calls…");
          } else if (evt.type === "tool_call") {
            const entry: ToolTraceEntry = {
              tool: evt.data.tool,
              arguments: evt.data.arguments,
            };
            collectedTools.push(entry);
            setActiveTools([...collectedTools]);
            setStatusLine(`Calling ${evt.data.tool}…`);
          } else if (evt.type === "tool_result") {
            const last = [...collectedTools]
              .reverse()
              .find((t) => t.tool === evt.data.tool && t.summary === undefined);
            if (last) {
              last.summary = evt.data.summary ?? "completed";
              last.ok = evt.data.ok ?? true;
              setActiveTools([...collectedTools]);
            }
            setStatusLine("Verifying numeric grounding before display…");
          } else if (evt.type === "final") {
            receivedFinal = true;
            const norm = normalizeFinalPayload(
              evt.data as unknown as Parameters<
                typeof normalizeFinalPayload
              >[0],
            );
            const assistantTurn: ChatTurn = {
              id: `a-${Date.now()}`,
              role: "assistant",
              text: norm.answer,
              verified: norm.verified,
              unverifiedNumbers: norm.unverifiedNumbers,
              modelVersion: norm.modelVersion,
              returnedModelId: norm.returnedModelId,
              tools: [...collectedTools],
              latencyMs: Math.round(performance.now() - t0),
            };
            setTurns((prev) => [...prev, assistantTurn]);
            setStatusLine(null);
          } else if (evt.type === "error") {
            setErrorMsg(`${evt.data.code}: ${evt.data.message}`);
            setStatusLine(null);
          } else if (evt.type === "done") {
            setStatusLine(null);
          }
        },
      });
      if (!receivedFinal && !controller.signal.aborted) {
        setStatusLine(null);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setErrorMsg("Request cancelled.");
      } else {
        setErrorMsg(
          err instanceof Error ? err.message : "Agent connection failed.",
        );
      }
      setStatusLine(null);
    } finally {
      setStreaming(false);
      setActiveTools([]);
      abortRef.current = null;
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitQuestion(question);
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label="HeatCheck Planner Agent"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-header">
          <div>
            <p className="eyebrow" style={{ margin: 0 }}>
              Read-Only Grounded Assistant
            </p>
            <h2 style={{ margin: "4px 0 0", fontSize: "20px" }}>
              PLANNER AGENT
            </h2>
          </div>
          <PillButton
            variant="secondary"
            size="sm"
            onClick={() => {
              abortRef.current?.abort();
              onClose();
            }}
            aria-label="Close agent drawer"
          >
            Close
          </PillButton>
        </div>

        <div className="drawer-body">
          {turns.length === 0 && !streaming && (
            <div style={{ marginBottom: "16px" }}>
              <p
                style={{ fontSize: "13px", color: "var(--mute)", marginTop: 0 }}
              >
                Ask about flagged product families, SHAP log-odds reasons,
                what-if sensitivity, or model health. Every number is checked
                against tool outputs before display.
              </p>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="starter-chip"
                    onClick={() => void submitQuestion(prompt)}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((turn) => (
            <div key={turn.id} className={`chat-turn chat-turn--${turn.role}`}>
              <div className="chat-turn-meta">
                <span className="eyebrow" style={{ margin: 0 }}>
                  {turn.role === "user" ? "Planner" : "HeatCheck Agent"}
                </span>
                {turn.role === "assistant" && (
                  <span
                    className={
                      turn.verified ? "badge badge--low" : "badge badge--medium"
                    }
                  >
                    {turn.verified ? "✓ VERIFIED" : "▲ UNVERIFIED"}
                  </span>
                )}
              </div>

              {turn.role === "assistant" &&
                turn.verified === false &&
                turn.unverifiedNumbers &&
                turn.unverifiedNumbers.length > 0 && (
                  <div
                    className="banner banner--warn"
                    style={{
                      margin: "8px 0",
                      padding: "8px 10px",
                      fontSize: "12px",
                    }}
                  >
                    <strong>Grounding warning:</strong> Unverified numbers
                    flagged by verifier: {turn.unverifiedNumbers.join(", ")}.
                  </div>
                )}

              <div className="chat-turn-text">{turn.text}</div>

              {turn.role === "assistant" &&
                turn.tools &&
                turn.tools.length > 0 && (
                  <details className="tool-trace">
                    <summary>Tool trace ({turn.tools.length})</summary>
                    <ul>
                      {turn.tools.map((t, idx) => (
                        <li key={`${t.tool}-${idx}`} className="mono">
                          <strong>{t.tool}</strong>
                          {t.arguments ? ` ${JSON.stringify(t.arguments)}` : ""}
                          {t.summary ? ` → ${t.summary}` : ""}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}

              {turn.role === "assistant" && turn.latencyMs !== undefined && (
                <div
                  className="mono"
                  style={{
                    fontSize: "11px",
                    color: "var(--mute)",
                    marginTop: "6px",
                  }}
                >
                  {turn.modelVersion ?? "lgbm-oof-sigmoid-v2"}
                  {turn.returnedModelId
                    ? ` · ${turn.returnedModelId}`
                    : ""} · {(turn.latencyMs / 1000).toFixed(2)}s
                </div>
              )}
            </div>
          ))}

          {streaming && (
            <div className="card card--subtle" role="status" aria-live="polite">
              <div style={{ fontSize: "13px", fontWeight: 500 }}>
                {statusLine ?? "Streaming…"}
              </div>
              {activeTools.length > 0 && (
                <ul
                  className="mono"
                  style={{
                    fontSize: "12px",
                    margin: "8px 0 0",
                    paddingLeft: "18px",
                  }}
                >
                  {activeTools.map((t, idx) => (
                    <li key={`${t.tool}-${idx}`}>
                      {t.tool}
                      {t.summary ? ` — ${t.summary}` : " (running…)"}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {errorMsg && (
            <div className="banner banner--danger" role="alert">
              <strong>Agent error:</strong> {errorMsg}
            </div>
          )}
        </div>

        <form className="drawer-footer" onSubmit={handleSubmit}>
          <label htmlFor="agent-question-input" className="sr-only">
            Ask about markdown risk
          </label>
          <input
            ref={inputRef}
            id="agent-question-input"
            type="text"
            className="hc-input"
            placeholder="Ask why a family is flagged or run a what-if…"
            value={question}
            maxLength={MAX_AGENT_QUESTION_CHARS}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={streaming}
          />
          {streaming ? (
            <PillButton
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleCancel}
            >
              Cancel
            </PillButton>
          ) : (
            <PillButton
              type="submit"
              variant="primary"
              size="sm"
              disabled={!question.trim()}
            >
              Send
            </PillButton>
          )}
        </form>
      </aside>
    </div>
  );
}
