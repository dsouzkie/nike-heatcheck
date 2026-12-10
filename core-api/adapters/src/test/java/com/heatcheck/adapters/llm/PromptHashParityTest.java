package com.heatcheck.adapters.llm;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.postRequestedFor;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.wireMockConfig;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.tomakehurst.wiremock.junit5.WireMockExtension;
import com.github.tomakehurst.wiremock.verification.LoggedRequest;
import com.heatcheck.adapters.web.AgentController;
import com.heatcheck.application.agent.AgentOrchestrator;
import com.heatcheck.application.agent.AgentToolExecutor;
import com.heatcheck.application.agent.NumericGroundingVerifier;
import com.heatcheck.application.port.LlmClient;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import java.time.Clock;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;

/**
 * Proves prompt-hash parity: the canonical SHA-256 hash exposed by {@code GET
 * /v1/agent/config-hash} matches the exact {@code SYSTEM_PROMPT}, tool definitions, model, and
 * temperature captured on the live outgoing HTTP wire by WireMock.
 */
class PromptHashParityTest {

  @RegisterExtension
  static WireMockExtension wm =
      WireMockExtension.newInstance().options(wireMockConfig().dynamicPort()).build();

  @Test
  void configHashEndpointMatchesExactOutgoingLiveWireRequest() throws Exception {
    ObjectMapper mapper = new ObjectMapper();
    wm.stubFor(
        post(urlEqualTo("/chat/completions"))
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(
                        """
                        {
                          "model": "gemini-2.5-flash-001",
                          "choices": [
                            {"message": {"role": "assistant", "content": "I cannot answer unrelated questions."}}
                          ],
                          "usage": {"prompt_tokens": 50, "completion_tokens": 10}
                        }
                        """)));

    ScoreStorePort store = mock(ScoreStorePort.class);
    MlServicePort ml = mock(MlServicePort.class);
    when(store.findActiveModelVersion()).thenReturn(Optional.of("lgbm-oof-sigmoid-v2"));
    HeatCheckApplicationService app =
        new HeatCheckApplicationService(store, ml, () -> {}, Clock.systemUTC());
    AgentToolExecutor toolExec = new AgentToolExecutor(app, store, ml);
    OpenAiCompatibleLlmClient liveClient =
        new OpenAiCompatibleLlmClient(wm.baseUrl(), "dummy-key", 5000, 0.0, 0.0, mapper);

    AgentOrchestrator orchestrator =
        new AgentOrchestrator(
            liveClient,
            toolExec,
            new NumericGroundingVerifier(),
            store,
            AgentOrchestrator.AgentConfig.defaults("gemini-2.5-flash"));

    // 1. Run live orchestrator -> sends real HTTP POST /chat/completions to WireMock
    orchestrator.run(
        new AgentOrchestrator.AgentRequest("Weather?", List.of(), "planner-1"),
        new AgentOrchestrator.AgentEventListener() {
          @Override
          public void onStart(String model) {}

          @Override
          public void onToolCall(int i, String t, Map<String, Object> a) {}

          @Override
          public void onToolResult(int i, String t, boolean ok, String s) {}

          @Override
          public void onToken(String d) {}

          @Override
          public void onFinal(AgentOrchestrator.AgentFinalPayload p) {}

          @Override
          public void onError(String c, String m) {}

          @Override
          public void onDone() {}
        },
        () -> false);

    // 2. Capture the exact outgoing JSON request from WireMock
    List<LoggedRequest> logged = wm.findAll(postRequestedFor(urlEqualTo("/chat/completions")));
    assertEquals(1, logged.size());
    JsonNode wireBody = mapper.readTree(logged.getFirst().getBodyAsString());

    String wireModel = wireBody.get("model").asText();
    double wireTemp = wireBody.get("temperature").asDouble();
    String wireSystemPrompt = wireBody.get("messages").get(0).get("content").asText();
    List<LlmClient.ToolDefinition> wireTools = new ArrayList<>();
    for (JsonNode t : wireBody.get("tools")) {
      JsonNode fn = t.get("function");
      Map<String, Object> params =
          mapper.convertValue(fn.get("parameters"), new TypeReference<Map<String, Object>>() {});
      wireTools.add(
          new LlmClient.ToolDefinition(
              fn.get("name").asText(), fn.get("description").asText(), params));
    }

    String hashFromWire =
        RecordReplayLlmClient.computePromptConfigHash(
            wireModel, wireTemp, wireSystemPrompt, wireTools);

    // 3. Assert exact equality with GET /v1/agent/config-hash
    AgentController controller = new AgentController(orchestrator, mock(RateLimiter.class));
    String hashFromEndpoint = (String) controller.configHash().get("promptConfigHash");

    assertEquals(hashFromWire, hashFromEndpoint);
  }
}
