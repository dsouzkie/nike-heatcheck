package com.heatcheck.application.agent;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.heatcheck.application.port.LlmClient;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.ProductFamily;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.WeeklyRiskScore;
import java.time.Clock;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentToolExecutorTest {

  @Test
  void executesAllFiveReadOnlyToolsDeterministicallyAndHandlesStructured422() {
    ScoreStorePort store = mock(ScoreStorePort.class);
    MlServicePort ml = mock(MlServicePort.class);
    LocalDate week = LocalDate.of(2020, 5, 25);
    ProductFamilyId f1 = new ProductFamilyId("0828047");
    ProductFamilyId f2 = new ProductFamilyId("0664133");

    when(store.findLatestScoredWeek()).thenReturn(Optional.of(week));
    when(store.findActiveModelVersion()).thenReturn(Optional.of("lgbm-oof-sigmoid-v2"));
    when(store.queryWatchlist(week, "lgbm-oof-sigmoid-v2", 0.2, 0, 5))
        .thenReturn(
            List.of(
                new ScoreStorePort.WatchlistRow(
                    f1,
                    "Denim",
                    "Trousers",
                    week,
                    0.59,
                    0.556,
                    1,
                    true,
                    "lgbm-oof-sigmoid-v2",
                    "NEW",
                    UUID.randomUUID())));
    when(store.countWatchlist(week, "lgbm-oof-sigmoid-v2", 0.2)).thenReturn(1L);
    when(store.findFamily(f1))
        .thenReturn(Optional.of(new ProductFamily(f1, "Denim", "Trousers", "Divided")));
    when(store.findFamily(f2))
        .thenReturn(Optional.of(new ProductFamily(f2, "Hoodie", "Sweater", "Divided")));
    when(store.findFamilyTimeline(f1))
        .thenReturn(
            List.of(new WeeklyRiskScore(f1, week, 0.59, 0.556, 1, true, "lgbm-oof-sigmoid-v2")));
    when(store.findFamilyTimeline(f2))
        .thenReturn(
            List.of(new WeeklyRiskScore(f2, week, 0.40, 0.310, 2, true, "lgbm-oof-sigmoid-v2")));
    when(ml.whatIf(any(), any(), any()))
        .thenThrow(new InvalidSimulationException("Edited value 9999 outside [p1, p99]"));

    HeatCheckApplicationService app =
        new HeatCheckApplicationService(store, ml, () -> {}, Clock.systemUTC());
    AgentToolExecutor exec = new AgentToolExecutor(app, store, ml);
    assertEquals(5, exec.toolDefinitions().size());

    var g = NumericGroundingVerifier.GroundingContext.builder();

    // 1. list_flagged_families (exposes raw_score_log_odds, no timestamps/traceIds/latency)
    var listRes =
        exec.execute(
            new LlmClient.ToolCall(
                "1", "list_flagged_families", Map.of("minRisk", 0.2, "limit", 5)),
            g);
    assertTrue(listRes.ok());
    assertTrue(listRes.deterministicPayloadJson().contains("\"raw_score_log_odds\":0.59"));
    assertTrue(listRes.deterministicPayloadJson().contains("\"horizon_weeks\":4"));
    assertFalse(listRes.deterministicPayloadJson().contains("traceId"));
    assertFalse(listRes.deterministicPayloadJson().contains("latency"));
    assertFalse(listRes.deterministicPayloadJson().contains("timestamp"));

    // 2. compare_families
    var cmpRes =
        exec.execute(
            new LlmClient.ToolCall(
                "2", "compare_families", Map.of("ids", List.of("0828047", "0664133"))),
            g);
    assertTrue(cmpRes.ok());
    assertTrue(cmpRes.deterministicPayloadJson().contains("0664133"));

    // 3. get_model_metrics
    var metRes = exec.execute(new LlmClient.ToolCall("3", "get_model_metrics", Map.of()), g);
    assertTrue(metRes.ok());
    assertTrue(metRes.deterministicPayloadJson().contains("lgbm-oof-sigmoid-v2"));

    // 4. run_whatif -> structured OUT_OF_BOUNDS_422 error (not uncaught exception)
    var wifRes =
        exec.execute(
            new LlmClient.ToolCall(
                "4",
                "run_whatif",
                Map.of(
                    "familyId",
                    "0828047",
                    "edits",
                    List.of(Map.of("feature", "velocity_ratio", "mode", "set", "value", 9999.0)))),
            g);
    assertFalse(wifRes.ok());
    assertTrue(wifRes.deterministicPayloadJson().contains("OUT_OF_BOUNDS_422"));
  }

  @Test
  void returnsStructuredErrorsOnMlOutageNotFoundInvalidArgsAndUnknownTool() {
    ScoreStorePort store = mock(ScoreStorePort.class);
    MlServicePort ml = mock(MlServicePort.class);
    LocalDate week = LocalDate.of(2020, 5, 25);
    when(store.findLatestScoredWeek()).thenReturn(Optional.of(week));
    when(ml.whatIf(any(), any(), any()))
        .thenThrow(new MlServiceUnavailableException("circuit open"));

    HeatCheckApplicationService app =
        new HeatCheckApplicationService(store, ml, () -> {}, Clock.systemUTC());
    AgentToolExecutor exec = new AgentToolExecutor(app, store, ml);
    var g = NumericGroundingVerifier.GroundingContext.builder();

    // ML_SERVICE_UNAVAILABLE structured error
    var outage =
        exec.execute(
            new LlmClient.ToolCall(
                "1",
                "run_whatif",
                Map.of(
                    "familyId",
                    "0828047",
                    "edits",
                    List.of(Map.of("feature", "velocity_ratio", "mode", "set", "value", 1.0)))),
            g);
    assertFalse(outage.ok());
    assertTrue(outage.deterministicPayloadJson().contains("ML_SERVICE_UNAVAILABLE"));

    // NOT_FOUND_OR_INVALID on missing familyId
    var missingArg = exec.execute(new LlmClient.ToolCall("2", "explain_flag", Map.of()), g);
    assertFalse(missingArg.ok());
    assertTrue(missingArg.deterministicPayloadJson().contains("NOT_FOUND_OR_INVALID"));

    // NOT_FOUND_OR_INVALID on compare_families with < 2 IDs
    var badCmp =
        exec.execute(
            new LlmClient.ToolCall("3", "compare_families", Map.of("ids", List.of("0828047"))), g);
    assertFalse(badCmp.ok());
    assertTrue(badCmp.deterministicPayloadJson().contains("NOT_FOUND_OR_INVALID"));

    // UNKNOWN_TOOL rejected cleanly
    var unknown = exec.execute(new LlmClient.ToolCall("4", "drop_database", Map.of()), g);
    assertFalse(unknown.ok());
    assertTrue(unknown.unknownTool());
    assertTrue(unknown.deterministicPayloadJson().contains("UNKNOWN_TOOL"));
  }
}
