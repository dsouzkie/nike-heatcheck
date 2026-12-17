package com.heatcheck.adapters.llm;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.LlmClient;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class RecordReplayLlmClientTest {

  @TempDir Path tempDir;

  private LlmClient.LlmRequest sampleRequest(String systemPrompt, String model) {
    return new LlmClient.LlmRequest(
        model,
        0.0,
        systemPrompt,
        List.of(LlmClient.ChatMessage.user("Why is 0828047 flagged?")),
        List.of(
            new LlmClient.ToolDefinition(
                "explain_flag",
                "Explain a family",
                Map.of(
                    "type", "object", "properties", Map.of("familyId", Map.of("type", "string"))))),
        800);
  }

  @Test
  void identicalRequestsHashIdenticallyAndDriftFailsReplay() {
    ObjectMapper mapper = new ObjectMapper();
    LlmClient.LlmRequest req1 = sampleRequest("System v1", "gpt-4o-mini-2024-07-18");
    LlmClient.LlmRequest req2 = sampleRequest("System v1", "gpt-4o-mini-2024-07-18");
    LlmClient.LlmRequest reqPromptChanged = sampleRequest("System v2", "gpt-4o-mini-2024-07-18");
    LlmClient.LlmRequest reqModelChanged = sampleRequest("System v1", "gpt-4o-2024-08-06");

    // Identical runs hash identically
    assertEquals(
        RecordReplayLlmClient.computeRequestHash(req1),
        RecordReplayLlmClient.computeRequestHash(req2));
    assertNotEquals(
        RecordReplayLlmClient.computeRequestHash(req1),
        RecordReplayLlmClient.computeRequestHash(reqPromptChanged));
    assertNotEquals(
        RecordReplayLlmClient.computeRequestHash(req1),
        RecordReplayLlmClient.computeRequestHash(reqModelChanged));

    // Record once
    LlmClient stubLive =
        r ->
            new LlmClient.LlmResponse(
                "Family 0828047 has 55.6% risk.",
                List.of(), 100, 20, 0.000027, "gpt-4o-mini-2024-07-18");
    RecordReplayLlmClient recorder =
        new RecordReplayLlmClient(RecordReplayLlmClient.Mode.RECORD, tempDir, stubLive, mapper);
    LlmClient.LlmResponse recorded = recorder.complete(req1);
    assertEquals("Family 0828047 has 55.6% risk.", recorded.content());

    // Replay succeeds on identical request
    RecordReplayLlmClient replayer =
        new RecordReplayLlmClient(RecordReplayLlmClient.Mode.REPLAY, tempDir, null, mapper);
    LlmClient.LlmResponse replayed = replayer.complete(req2);
    assertEquals(recorded.content(), replayed.content());
    assertEquals("gpt-4o-mini-2024-07-18", replayed.returnedModelId());

    // Replay FAILS immediately when prompt or model changes without re-recording
    assertThrows(IllegalStateException.class, () -> replayer.complete(reqPromptChanged));
    assertThrows(IllegalStateException.class, () -> replayer.complete(reqModelChanged));
  }
}
