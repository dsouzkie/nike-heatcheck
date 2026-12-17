package com.heatcheck.application.port;

import java.util.List;
import java.util.Map;

/**
 * Pure-Java LLM provider abstraction (ADR-0021). Implemented by {@code FakeLlmClient}, {@code
 * RecordReplayLlmClient}, and {@code OpenAiCompatibleLlmClient}.
 */
public interface LlmClient {

  LlmResponse complete(LlmRequest request);

  record LlmRequest(
      String model,
      double temperature,
      String systemPrompt,
      List<ChatMessage> messages,
      List<ToolDefinition> tools,
      int maxTokens) {}

  record ChatMessage(String role, String content, String toolCallId, List<ToolCall> toolCalls) {
    public static ChatMessage user(String content) {
      return new ChatMessage("user", content, null, List.of());
    }

    public static ChatMessage assistant(String content, List<ToolCall> toolCalls) {
      return new ChatMessage("assistant", content, null, toolCalls != null ? toolCalls : List.of());
    }

    public static ChatMessage tool(String toolCallId, String content) {
      return new ChatMessage("tool", content, toolCallId, List.of());
    }
  }

  record ToolDefinition(String name, String description, Map<String, Object> parametersSchema) {}

  record ToolCall(
      String id, String name, Map<String, Object> arguments, Map<String, Object> extraContent) {
    public ToolCall(String id, String name, Map<String, Object> arguments) {
      this(id, name, arguments, null);
    }
  }

  record LlmResponse(
      String content,
      List<ToolCall> toolCalls,
      int promptTokens,
      int completionTokens,
      double estimatedCostUsd,
      String returnedModelId) {}
}
