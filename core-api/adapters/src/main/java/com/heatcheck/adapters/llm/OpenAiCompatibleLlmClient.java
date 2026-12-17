package com.heatcheck.adapters.llm;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.LlmClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

/**
 * Live OpenAI-compatible REST adapter for {@link LlmClient} (ADR-0021).
 *
 * <p>Uses {@code temperature=0.0}, captures the pinned {@code returnedModelId}, and computes {@code
 * estimatedCostUsd} from dated pricing configuration.
 */
public class OpenAiCompatibleLlmClient implements LlmClient {

  private final RestClient restClient;
  private final String apiKey;
  private final double inputUsdPer1M;
  private final double outputUsdPer1M;
  private final ObjectMapper objectMapper;

  public OpenAiCompatibleLlmClient(
      String baseUrl,
      String apiKey,
      int timeoutMs,
      double inputUsdPer1M,
      double outputUsdPer1M,
      ObjectMapper objectMapper) {
    SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
    factory.setConnectTimeout(Duration.ofMillis(Math.min(timeoutMs, 5_000)));
    factory.setReadTimeout(Duration.ofMillis(timeoutMs));
    this.restClient = RestClient.builder().baseUrl(baseUrl).requestFactory(factory).build();
    this.apiKey = apiKey;
    this.inputUsdPer1M = inputUsdPer1M;
    this.outputUsdPer1M = outputUsdPer1M;
    this.objectMapper = objectMapper;
  }

  @Override
  public LlmResponse complete(LlmRequest request) {
    if (apiKey == null || apiKey.isBlank()) {
      throw new IllegalStateException("LLM_API_KEY is not configured for live LLM calls");
    }

    List<Map<String, Object>> apiMessages = new ArrayList<>();
    apiMessages.add(Map.of("role", "system", "content", request.systemPrompt()));
    for (ChatMessage m : request.messages()) {
      Map<String, Object> msg = new LinkedHashMap<>();
      msg.put("role", m.role());
      msg.put("content", m.content() != null ? m.content() : "");
      if (m.toolCallId() != null) {
        msg.put("tool_call_id", m.toolCallId());
      }
      if (m.toolCalls() != null && !m.toolCalls().isEmpty()) {
        List<Map<String, Object>> tcs = new ArrayList<>();
        for (ToolCall tc : m.toolCalls()) {
          Map<String, Object> tcMap = new LinkedHashMap<>();
          tcMap.put("id", tc.id());
          tcMap.put("type", "function");
          tcMap.put("function", Map.of("name", tc.name(), "arguments", writeJson(tc.arguments())));
          if (tc.extraContent() != null && !tc.extraContent().isEmpty()) {
            tcMap.put("extra_content", tc.extraContent());
          }
          tcs.add(tcMap);
        }
        msg.put("tool_calls", tcs);
      }
      apiMessages.add(msg);
    }

    List<Map<String, Object>> apiTools =
        request.tools().stream()
            .map(
                t ->
                    Map.<String, Object>of(
                        "type",
                        "function",
                        "function",
                        Map.of(
                            "name",
                            t.name(),
                            "description",
                            t.description(),
                            "parameters",
                            t.parametersSchema())))
            .toList();

    Map<String, Object> body = new LinkedHashMap<>();
    body.put("model", request.model());
    body.put("temperature", request.temperature());
    body.put("max_tokens", request.maxTokens());
    body.put("messages", apiMessages);
    if (!apiTools.isEmpty()) {
      body.put("tools", apiTools);
      body.put("tool_choice", "auto");
    }

    String raw =
        restClient
            .post()
            .uri("/chat/completions")
            .header(HttpHeaders.AUTHORIZATION, "Bearer " + apiKey)
            .contentType(MediaType.APPLICATION_JSON)
            .body(body)
            .retrieve()
            .body(String.class);

    return parseResponse(raw, request.model());
  }

  private LlmResponse parseResponse(String raw, String fallbackModel) {
    try {
      JsonNode root = objectMapper.readTree(raw);
      String returnedModel = root.hasNonNull("model") ? root.get("model").asText() : fallbackModel;
      JsonNode usage = root.path("usage");
      int promptTokens = usage.path("prompt_tokens").asInt(0);
      int completionTokens = usage.path("completion_tokens").asInt(0);
      double estimatedCostUsd =
          (promptTokens * inputUsdPer1M + completionTokens * outputUsdPer1M) / 1_000_000.0;

      JsonNode msg = root.path("choices").path(0).path("message");
      String content = msg.path("content").isTextual() ? msg.get("content").asText() : "";
      List<ToolCall> toolCalls = new ArrayList<>();
      JsonNode tcArray = msg.path("tool_calls");
      if (tcArray.isArray()) {
        for (JsonNode tcNode : tcArray) {
          String id = tcNode.path("id").asText();
          String name = tcNode.path("function").path("name").asText();
          String argJson = tcNode.path("function").path("arguments").asText("{}");
          Map<String, Object> args =
              objectMapper.readValue(argJson, new TypeReference<Map<String, Object>>() {});
          Map<String, Object> extraContent = null;
          if (tcNode.hasNonNull("extra_content") && tcNode.get("extra_content").isObject()) {
            extraContent =
                objectMapper.convertValue(
                    tcNode.get("extra_content"), new TypeReference<Map<String, Object>>() {});
          }
          toolCalls.add(new ToolCall(id, name, args, extraContent));
        }
      }
      return new LlmResponse(
          content, toolCalls, promptTokens, completionTokens, estimatedCostUsd, returnedModel);
    } catch (Exception ex) {
      throw new IllegalStateException(
          "Failed to parse LLM provider response: " + ex.getMessage(), ex);
    }
  }

  private String writeJson(Object obj) {
    try {
      return objectMapper.writeValueAsString(obj);
    } catch (Exception ex) {
      return "{}";
    }
  }
}
