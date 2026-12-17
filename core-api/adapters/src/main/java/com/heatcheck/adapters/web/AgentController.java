package com.heatcheck.adapters.web;

import com.heatcheck.adapters.llm.RecordReplayLlmClient;
import com.heatcheck.application.agent.AgentOrchestrator;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.domain.RateLimitExceededException;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/**
 * SSE endpoint for HeatCheck's grounded AI agent ({@code POST /v1/agent/chat}, ADR-0022).
 *
 * <p>Uses {@code schema_version: "1.0"} on every SSE frame, rejects non-user client history turns,
 * enforces per-caller rate limiting, and cancels the agent loop immediately on client disconnect.
 */
@RestController
@RequestMapping("/v1/agent")
public class AgentController {

  public static final String SSE_SCHEMA_VERSION = "1.0";
  private static final Logger log = LoggerFactory.getLogger(AgentController.class);

  private final AgentOrchestrator orchestrator;
  private final RateLimiter rateLimiter;

  public AgentController(AgentOrchestrator orchestrator, RateLimiter rateLimiter) {
    this.orchestrator = orchestrator;
    this.rateLimiter = rateLimiter;
  }

  /**
   * Exposes the canonical SHA-256 hash of the live {@code SYSTEM_PROMPT}, tool schemas +
   * descriptions, configured model, and temperature so {@code agent-evals/run_eval.py} keys resume
   * checkpoints against the exact live prompt configuration (ADR-0021).
   */
  @GetMapping("/config-hash")
  public Map<String, Object> configHash() {
    String model = orchestrator.config().model();
    String hash =
        RecordReplayLlmClient.computePromptConfigHash(
            model, 0.0, AgentOrchestrator.SYSTEM_PROMPT, orchestrator.toolDefinitions());
    return Map.of("model", model, "temperature", 0.0, "promptConfigHash", hash);
  }

  @PostMapping(value = "/chat", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
  public SseEmitter chat(@Valid @RequestBody AgentChatRequest req, Authentication auth) {
    String caller = auth != null ? auth.getName() : "anonymous";
    RateLimiter.RateLimitDecision decision = rateLimiter.tryConsume("agent:" + caller);
    if (!decision.allowed()) {
      throw new RateLimitExceededException(
          "Agent chat rate limit exceeded for caller " + caller, decision.retryAfterSeconds());
    }

    List<String> userHistory = new ArrayList<>();
    if (req.history() != null) {
      if (req.history().size() > AgentOrchestrator.MAX_USER_HISTORY_TURNS) {
        throw new IllegalArgumentException(
            "history exceeds maximum of "
                + AgentOrchestrator.MAX_USER_HISTORY_TURNS
                + " user turns");
      }
      for (HistoryTurn turn : req.history()) {
        if (turn.role() == null || !"user".equalsIgnoreCase(turn.role())) {
          throw new IllegalArgumentException(
              "Only 'user' history turns are accepted from the client");
        }
        if (turn.content() != null && !turn.content().isBlank()) {
          userHistory.add(turn.content());
        }
      }
    }
    if (req.question().length() > AgentOrchestrator.MAX_QUESTION_CHARS) {
      throw new IllegalArgumentException(
          "question exceeds maximum length of "
              + AgentOrchestrator.MAX_QUESTION_CHARS
              + " characters");
    }

    String traceId = UUID.randomUUID().toString();
    SseEmitter emitter = new SseEmitter(60_000L);
    AtomicBoolean cancelled = new AtomicBoolean(false);
    emitter.onCompletion(() -> cancelled.set(true));
    emitter.onTimeout(() -> cancelled.set(true));
    emitter.onError(ex -> cancelled.set(true));

    AgentOrchestrator.AgentEventListener listener =
        new AgentOrchestrator.AgentEventListener() {
          @Override
          public void onStart(String model) {
            send(
                emitter,
                cancelled,
                "start",
                Map.of("schema_version", SSE_SCHEMA_VERSION, "traceId", traceId, "model", model));
          }

          @Override
          public void onToolCall(int iteration, String toolName, Map<String, Object> arguments) {
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("schema_version", SSE_SCHEMA_VERSION);
            data.put("traceId", traceId);
            data.put("iteration", iteration);
            data.put("tool", toolName);
            data.put("arguments", arguments != null ? arguments : Map.of());
            send(emitter, cancelled, "tool_call", data);
          }

          @Override
          public void onToolResult(int iteration, String toolName, boolean ok, String summary) {
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("schema_version", SSE_SCHEMA_VERSION);
            data.put("traceId", traceId);
            data.put("iteration", iteration);
            data.put("tool", toolName);
            data.put("ok", ok);
            data.put("summary", summary);
            send(emitter, cancelled, "tool_result", data);
          }

          @Override
          public void onToken(String delta) {
            send(
                emitter,
                cancelled,
                "token",
                Map.of("schema_version", SSE_SCHEMA_VERSION, "traceId", traceId, "delta", delta));
          }

          @Override
          public void onFinal(AgentOrchestrator.AgentFinalPayload p) {
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("schema_version", SSE_SCHEMA_VERSION);
            data.put("traceId", traceId);
            data.put("answer", p.answer());
            data.put("verified", p.verified());
            data.put("unverifiedNumbers", p.unverifiedNumbers());
            data.put("unverifiedFamilyIds", p.unverifiedFamilyIds());
            data.put("modelVersion", p.modelVersion());
            data.put("returnedModelId", p.returnedModelId());
            data.put("iterations", p.iterations());
            data.put("totalTokens", p.totalTokens());
            data.put("estimatedCostUsd", p.estimatedCostUsd());
            send(emitter, cancelled, "final", data);
          }

          @Override
          public void onError(String code, String message) {
            send(
                emitter,
                cancelled,
                "error",
                Map.of(
                    "schema_version",
                    SSE_SCHEMA_VERSION,
                    "traceId",
                    traceId,
                    "code",
                    code,
                    "message",
                    message));
          }

          @Override
          public void onDone() {
            send(
                emitter,
                cancelled,
                "done",
                Map.of("schema_version", SSE_SCHEMA_VERSION, "traceId", traceId));
          }

          @Override
          public void onUnknownToolRejected(String c, String toolName) {
            log.warn(
                "Rejected unknown agent tool '{}' requested by caller={} traceId={}",
                toolName,
                c,
                traceId);
          }
        };

    try {
      orchestrator.run(
          new AgentOrchestrator.AgentRequest(req.question(), userHistory, caller),
          listener,
          cancelled::get);
    } catch (Exception ex) {
      log.error("Agent execution failed traceId={}: {}", traceId, ex.getMessage());
      send(
          emitter,
          cancelled,
          "error",
          Map.of(
              "schema_version",
              SSE_SCHEMA_VERSION,
              "traceId",
              traceId,
              "code",
              "UPSTREAM_ERROR",
              "message",
              ex.getMessage() != null ? ex.getMessage() : "Agent error"));
      send(
          emitter,
          cancelled,
          "done",
          Map.of("schema_version", SSE_SCHEMA_VERSION, "traceId", traceId));
    } finally {
      emitter.complete();
    }
    return emitter;
  }

  private static void send(
      SseEmitter emitter, AtomicBoolean cancelled, String eventName, Object data) {
    if (cancelled.get()) {
      return;
    }
    try {
      emitter.send(SseEmitter.event().name(eventName).data(data, MediaType.APPLICATION_JSON));
    } catch (IOException ex) {
      cancelled.set(true);
    }
  }

  public record HistoryTurn(@NotBlank String role, @NotBlank String content) {}

  public record AgentChatRequest(@NotBlank String question, List<@Valid HistoryTurn> history) {}
}
