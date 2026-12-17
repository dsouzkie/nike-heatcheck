package com.heatcheck.adapters.llm;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.agent.SimpleJson;
import com.heatcheck.application.port.LlmClient;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Hash-gated record/replay {@link LlmClient} (ADR-0021).
 *
 * <p>Every fixture is keyed by {@code SHA-256(canonical_json(model, temperature, systemPrompt,
 * messages, tools))}. In {@code REPLAY} mode, any prompt, tool-schema, or model change without
 * explicit re-recording fails immediately.
 */
public class RecordReplayLlmClient implements LlmClient {

  public enum Mode {
    REPLAY,
    RECORD
  }

  private final Mode mode;
  private final Path fixturesDir;
  private final LlmClient delegate;
  private final ObjectMapper objectMapper;

  public RecordReplayLlmClient(
      Mode mode, Path fixturesDir, LlmClient delegate, ObjectMapper objectMapper) {
    this.mode = mode;
    this.fixturesDir = fixturesDir;
    this.delegate = delegate;
    this.objectMapper = objectMapper;
  }

  public static String computeRequestHash(LlmRequest req) {
    List<Map<String, Object>> canonMsgs =
        req.messages().stream()
            .map(
                m -> {
                  Map<String, Object> map = new LinkedHashMap<>();
                  map.put("role", m.role());
                  map.put("content", m.content());
                  map.put("toolCallId", m.toolCallId());
                  map.put(
                      "toolCalls",
                      m.toolCalls().stream()
                          .map(
                              tc ->
                                  Map.of(
                                      "id",
                                      tc.id(),
                                      "name",
                                      tc.name(),
                                      "arguments",
                                      tc.arguments()))
                          .toList());
                  return map;
                })
            .toList();

    List<Map<String, Object>> canonTools =
        req.tools().stream()
            .map(
                t -> {
                  Map<String, Object> map = new LinkedHashMap<>();
                  map.put("name", t.name());
                  map.put("description", t.description());
                  map.put("parametersSchema", t.parametersSchema());
                  return map;
                })
            .toList();

    Map<String, Object> envelope = new LinkedHashMap<>();
    envelope.put("model", req.model());
    envelope.put("temperature", req.temperature());
    envelope.put("systemPrompt", req.systemPrompt());
    envelope.put("messages", canonMsgs);
    envelope.put("tools", canonTools);

    return sha256Hex(SimpleJson.canonical(envelope));
  }

  /**
   * Canonical SHA-256 hash of the live prompt configuration: {@code (model, temperature,
   * systemPrompt, tool definitions)}. Used to key {@code agent-evals} resume checkpoints
   * (ADR-0021).
   */
  public static String computePromptConfigHash(
      String model, double temperature, String systemPrompt, List<LlmClient.ToolDefinition> tools) {
    List<Map<String, Object>> canonTools =
        tools.stream()
            .map(
                t -> {
                  Map<String, Object> map = new LinkedHashMap<>();
                  map.put("name", t.name());
                  map.put("description", t.description());
                  map.put("parametersSchema", t.parametersSchema());
                  return map;
                })
            .toList();
    Map<String, Object> envelope = new LinkedHashMap<>();
    envelope.put("model", model);
    envelope.put("temperature", temperature);
    envelope.put("systemPrompt", systemPrompt);
    envelope.put("tools", canonTools);
    return sha256Hex(SimpleJson.canonical(envelope));
  }

  private static String sha256Hex(String canonical) {
    try {
      MessageDigest md = MessageDigest.getInstance("SHA-256");
      return HexFormat.of().formatHex(md.digest(canonical.getBytes(StandardCharsets.UTF_8)));
    } catch (NoSuchAlgorithmException ex) {
      throw new IllegalStateException("SHA-256 unavailable", ex);
    }
  }

  @Override
  public LlmResponse complete(LlmRequest request) {
    String hash = computeRequestHash(request);
    Path fixtureFile = fixturesDir.resolve(hash + ".json");

    if (mode == Mode.REPLAY) {
      if (!Files.isRegularFile(fixtureFile)) {
        throw new IllegalStateException(
            "Replay fixture hash miss (prompt/tool-schema/model changed without re-recording): "
                + hash);
      }
      try {
        return objectMapper.readValue(fixtureFile.toFile(), LlmResponse.class);
      } catch (IOException ex) {
        throw new IllegalStateException("Failed to read replay fixture " + fixtureFile, ex);
      }
    }

    if (delegate == null) {
      throw new IllegalStateException("RECORD mode requires a non-null live LlmClient delegate");
    }
    LlmResponse live = delegate.complete(request);
    try {
      Files.createDirectories(fixturesDir);
      objectMapper.writerWithDefaultPrettyPrinter().writeValue(fixtureFile.toFile(), live);
    } catch (IOException ex) {
      throw new IllegalStateException("Failed to write replay fixture " + fixtureFile, ex);
    }
    return live;
  }
}
