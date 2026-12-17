package com.heatcheck.adapters.llm;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.containing;
import static com.github.tomakehurst.wiremock.client.WireMock.equalTo;
import static com.github.tomakehurst.wiremock.client.WireMock.matchingJsonPath;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.postRequestedFor;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.wireMockConfig;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.tomakehurst.wiremock.junit5.WireMockExtension;
import com.heatcheck.application.port.LlmClient;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;

/**
 * Verifies {@link OpenAiCompatibleLlmClient} works with arbitrary {@code LLM_BASE_URL} and {@code
 * LLM_MODEL} (e.g. Gemini free tier / Groq OpenAI-compatible endpoints) for both plain text and
 * tool-calling responses, with zero live API keys required (ADR-0021).
 */
class OpenAiCompatibleLlmClientWireMockTest {

  @RegisterExtension
  static WireMockExtension wm =
      WireMockExtension.newInstance().options(wireMockConfig().dynamicPort()).build();

  @BeforeEach
  void reset() {
    wm.resetAll();
  }

  @Test
  void supportsArbitraryBaseUrlAndModelForToolCallsAndChatCompletions() {
    String customBaseUrl = wm.baseUrl() + "/v1beta/openai";
    wm.stubFor(
        post(urlEqualTo("/v1beta/openai/chat/completions"))
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(
                        """
                        {
                          "id": "chatcmpl-test-1",
                          "model": "gemini-2.5-flash-001",
                          "choices": [
                            {
                              "index": 0,
                              "message": {
                                "role": "assistant",
                                "content": null,
                                "tool_calls": [
                                  {
                                    "id": "call_abc123",
                                    "type": "function",
                                    "function": {
                                      "name": "explain_flag",
                                      "arguments": "{\\"familyId\\":\\"0828047\\",\\"week\\":\\"2020-05-25\\"}"
                                    }
                                  }
                                ]
                              },
                              "finish_reason": "tool_calls"
                            }
                          ],
                          "usage": {
                            "prompt_tokens": 140,
                            "completion_tokens": 22,
                            "total_tokens": 162
                          }
                        }
                        """)));

    OpenAiCompatibleLlmClient client =
        new OpenAiCompatibleLlmClient(
            customBaseUrl, "dummy-test-key", 5000, 0.0, 0.0, new ObjectMapper());

    LlmClient.LlmResponse resp =
        client.complete(
            new LlmClient.LlmRequest(
                "gemini-2.5-flash",
                0.0,
                "System prompt",
                List.of(LlmClient.ChatMessage.user("Explain 0828047")),
                List.of(
                    new LlmClient.ToolDefinition(
                        "explain_flag",
                        "Explain family",
                        Map.of("type", "object", "properties", Map.of()))),
                800));

    assertEquals("gemini-2.5-flash-001", resp.returnedModelId());
    assertEquals(140, resp.promptTokens());
    assertEquals(22, resp.completionTokens());
    assertEquals(0.0, resp.estimatedCostUsd(), 1e-12);
    assertEquals(1, resp.toolCalls().size());
    assertEquals("call_abc123", resp.toolCalls().getFirst().id());
    assertEquals("explain_flag", resp.toolCalls().getFirst().name());
    assertEquals("0828047", resp.toolCalls().getFirst().arguments().get("familyId"));

    wm.verify(
        1,
        postRequestedFor(urlEqualTo("/v1beta/openai/chat/completions"))
            .withHeader("Authorization", equalTo("Bearer dummy-test-key"))
            .withRequestBody(matchingJsonPath("$.model", equalTo("gemini-2.5-flash")))
            .withRequestBody(matchingJsonPath("$.temperature", equalTo("0.0"))));

    // Plain text completion on a second arbitrary base URL (e.g. Groq)
    wm.stubFor(
        post(urlEqualTo("/openai/v1/chat/completions"))
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(
                        """
                        {
                          "model": "llama-3.3-70b-versatile",
                          "choices": [
                            {
                              "message": {
                                "role": "assistant",
                                "content": "Family 0828047 has 55.6% risk."
                              }
                            }
                          ],
                          "usage": {"prompt_tokens": 90, "completion_tokens": 12}
                        }
                        """)));
    OpenAiCompatibleLlmClient groqClient =
        new OpenAiCompatibleLlmClient(
            wm.baseUrl() + "/openai/v1", "dummy-groq", 5000, 0.0, 0.0, new ObjectMapper());
    LlmClient.LlmResponse plain =
        groqClient.complete(
            new LlmClient.LlmRequest(
                "llama-3.3-70b-versatile",
                0.0,
                "System",
                List.of(LlmClient.ChatMessage.user("Hi")),
                List.of(),
                200));
    assertEquals("llama-3.3-70b-versatile", plain.returnedModelId());
    assertTrue(plain.toolCalls().isEmpty());
    assertEquals("Family 0828047 has 55.6% risk.", plain.content());
  }

  @Test
  void preservesAndEchoesExtraContentThoughtSignatureOnToolCalls() {
    wm.stubFor(
        post(urlEqualTo("/v1beta/openai/chat/completions"))
            .inScenario("thought-sig")
            .whenScenarioStateIs("Started")
            .willSetStateTo("turn-2")
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(
                        """
                        {
                          "model": "gemini-3.5-flash-lite",
                          "choices": [
                            {
                              "message": {
                                "role": "assistant",
                                "content": null,
                                "tool_calls": [
                                  {
                                    "id": "call_sig_1",
                                    "type": "function",
                                    "function": {
                                      "name": "explain_flag",
                                      "arguments": "{\\"familyId\\":\\"0828047\\"}"
                                    },
                                    "extra_content": {
                                      "google": {
                                        "thought_signature": "sig-abc-123"
                                      }
                                    }
                                  }
                                ]
                              }
                            }
                          ],
                          "usage": {"prompt_tokens": 50, "completion_tokens": 10}
                        }
                        """)));
    wm.stubFor(
        post(urlEqualTo("/v1beta/openai/chat/completions"))
            .inScenario("thought-sig")
            .whenScenarioStateIs("turn-2")
            .withRequestBody(containing("sig-abc-123"))
            .withRequestBody(containing("extra_content"))
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(
                        """
                        {
                          "model": "gemini-3.5-flash-lite",
                          "choices": [
                            {
                              "message": {
                                "role": "assistant",
                                "content": "Verified answer."
                              }
                            }
                          ],
                          "usage": {"prompt_tokens": 70, "completion_tokens": 8}
                        }
                        """)));

    OpenAiCompatibleLlmClient client =
        new OpenAiCompatibleLlmClient(
            wm.baseUrl() + "/v1beta/openai", "dummy-key", 5000, 0.0, 0.0, new ObjectMapper());
    LlmClient.LlmResponse turn1 =
        client.complete(
            new LlmClient.LlmRequest(
                "gemini-3.5-flash-lite",
                0.0,
                "System",
                List.of(LlmClient.ChatMessage.user("Why?")),
                List.of(),
                200));
    assertEquals(1, turn1.toolCalls().size());
    assertNotNull(turn1.toolCalls().get(0).extraContent());

    LlmClient.LlmResponse turn2 =
        client.complete(
            new LlmClient.LlmRequest(
                "gemini-3.5-flash-lite",
                0.0,
                "System",
                List.of(
                    LlmClient.ChatMessage.user("Why?"),
                    LlmClient.ChatMessage.assistant(turn1.content(), turn1.toolCalls()),
                    LlmClient.ChatMessage.tool("call_sig_1", "{}")),
                List.of(),
                200));
    assertEquals("Verified answer.", turn2.content());
  }

  @Test
  void failsClosedWhenApiKeyIsBlank() {
    OpenAiCompatibleLlmClient client =
        new OpenAiCompatibleLlmClient(wm.baseUrl(), "", 5000, 0.0, 0.0, new ObjectMapper());
    assertThrows(
        IllegalStateException.class,
        () ->
            client.complete(
                new LlmClient.LlmRequest(
                    "gemini-2.5-flash",
                    0.0,
                    "System",
                    List.of(LlmClient.ChatMessage.user("Hi")),
                    List.of(),
                    100)));
  }
}
