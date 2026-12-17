package com.heatcheck.application.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.heatcheck.application.port.CacheInvalidationPort;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.domain.Flag;
import com.heatcheck.domain.FlagStatus;
import com.heatcheck.domain.IdempotencyConflictException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.NotFoundException;
import com.heatcheck.domain.ProductFamily;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.Simulation;
import com.heatcheck.domain.WeeklyRiskScore;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

@ExtendWith(MockitoExtension.class)
class HeatCheckApplicationServiceTest {

  @Mock private ScoreStorePort store;
  @Mock private MlServicePort mlService;
  @Mock private CacheInvalidationPort cache;

  private HeatCheckApplicationService service;
  private final Instant fixedNow = Instant.parse("2020-05-26T12:00:00Z");

  @BeforeEach
  void setUp() {
    service =
        new HeatCheckApplicationService(
            store, mlService, cache, Clock.fixed(fixedNow, ZoneOffset.UTC));
  }

  @Test
  void watchlistUsesLatestWeekAndActiveModelVersion() {
    LocalDate wk = LocalDate.of(2020, 5, 25);
    when(store.findLatestScoredWeek()).thenReturn(Optional.of(wk));
    when(store.findActiveModelVersion()).thenReturn(Optional.of("lgbm-oof-sigmoid-v2"));
    ScoreStorePort.WatchlistRow row =
        new ScoreStorePort.WatchlistRow(
            new ProductFamilyId("0828047"),
            "Denim",
            "Trousers",
            wk,
            0.72,
            0.31,
            1,
            true,
            "lgbm-oof-sigmoid-v2",
            "NEW",
            UUID.randomUUID());
    when(store.queryWatchlist(wk, "lgbm-oof-sigmoid-v2", 0.2, 0, 20)).thenReturn(List.of(row));
    when(store.countWatchlist(wk, "lgbm-oof-sigmoid-v2", 0.2)).thenReturn(1L);

    HeatCheckApplicationService.WatchlistPage page = service.getWatchlist(null, 0.2, 0, 20);
    assertEquals(1L, page.totalElements());
    assertEquals("0828047", page.items().getFirst().familyId().value());
  }

  @Test
  void watchlistCacheHitSkipsPostgresFindLatestScoredWeek() {
    LocalDate wk = LocalDate.of(2020, 5, 25);
    HeatCheckApplicationService.WatchlistPage cachedPage =
        new HeatCheckApplicationService.WatchlistPage(
            wk, "lgbm-oof-sigmoid-v2", 0, 20, 1L, List.of());
    com.heatcheck.application.port.WatchlistCachePort cachePort =
        org.mockito.Mockito.mock(com.heatcheck.application.port.WatchlistCachePort.class);
    when(cachePort.get(null, 0.0, 0, 20)).thenReturn(Optional.of(cachedPage));

    HeatCheckApplicationService cachedService =
        new HeatCheckApplicationService(
            store, mlService, cache, cachePort, Clock.fixed(fixedNow, ZoneOffset.UTC));

    HeatCheckApplicationService.WatchlistPage result = cachedService.getWatchlist(null, 0.0, 0, 20);
    assertEquals(1L, result.totalElements());
    verify(store, never()).findLatestScoredWeek();
    verify(store, never()).queryWatchlist(any(), any(), eq(0.0), eq(0), eq(20));
  }

  @Test
  void simulationReplaysOnSameKeyAndPayloadAndRejectsConflictOnDifferentPayload() {
    ProductFamilyId fam = new ProductFamilyId("0828047");
    LocalDate wk = LocalDate.of(2020, 5, 25);
    List<MlServicePort.FeatureEditCommand> edits1 =
        List.of(new MlServicePort.FeatureEditCommand("active_variants", "multiply", 0.8));
    List<MlServicePort.FeatureEditCommand> edits2 =
        List.of(new MlServicePort.FeatureEditCommand("active_variants", "multiply", 0.5));

    when(store.findSimulationByIdempotencyKey("idem-1")).thenReturn(Optional.empty());
    when(mlService.whatIf(fam, wk, edits1))
        .thenReturn(
            new MlServicePort.WhatIfResult(
                0.70, 0.30, 0.60, 0.24, -0.10, -0.06, "v2", "Model sensitivity...", "{}"));

    Simulation created = service.runSimulation("idem-1", fam, wk, edits1);
    verify(store).saveSimulation(any(Simulation.class));

    // Same key + same payload -> replay without calling mlService again
    when(store.findSimulationByIdempotencyKey("idem-1")).thenReturn(Optional.of(created));
    Simulation replayed = service.runSimulation("idem-1", fam, wk, edits1);
    assertEquals(created.id(), replayed.id());

    // Same key + DIFFERENT payload -> 409 IdempotencyConflictException
    assertThrows(
        IdempotencyConflictException.class, () -> service.runSimulation("idem-1", fam, wk, edits2));
  }

  @Test
  void updateFlagTransitionsAndInvalidatesCache() {
    UUID flagId = UUID.randomUUID();
    Flag existing =
        Flag.raiseNew(
            flagId,
            UUID.randomUUID(),
            new ProductFamilyId("0828047"),
            LocalDate.of(2020, 5, 25),
            "v2",
            fixedNow);
    when(store.findFlagById(flagId)).thenReturn(Optional.of(existing));

    Flag updated = service.updateFlag(flagId, FlagStatus.ACKNOWLEDGED, "Checking stock", "alice");
    assertEquals(FlagStatus.ACKNOWLEDGED, updated.status());
    verify(store).saveFlag(eq(updated), eq("alice"), eq("FLAG_STATUS_CHANGED"), any());
    verify(cache).invalidateWatchlist();
  }

  @Test
  void familyDetailExplanationAndImportWorkCleanly() {
    ProductFamilyId fam = new ProductFamilyId("0828047");
    LocalDate wk = LocalDate.of(2020, 5, 25);
    WeeklyRiskScore score = new WeeklyRiskScore(fam, wk, 0.72, 0.31, 1, true, "v2");

    when(store.findFamily(fam))
        .thenReturn(Optional.of(new ProductFamily(fam, "Denim", "Trousers", "Divided")));
    when(store.findFamilyTimeline(fam)).thenReturn(List.of(score));
    assertEquals(1, service.getFamilyDetail(fam).timeline().size());

    when(store.findActiveModelVersion()).thenReturn(Optional.of("v2"));
    Reason r = new Reason("pi_w", 0.88, 0.4, "log-odds", "increases_risk", "PI 0.88");
    when(store.findStoredReasons(fam, wk, "v2")).thenReturn(List.of(r));
    assertEquals(1, service.getExplanation(fam, wk).reasons().size());
    verify(mlService, never()).explain(any(), any(), eq(5));

    when(store.batchUpsertWeeklyScores(List.of(score))).thenReturn(1);
    assertEquals(1, service.importWeeklyScores("v2", LocalDate.of(2020, 5, 25), List.of(score)));
    verify(cache).invalidateWatchlist();

    service.completeScoringRun();
    assertThrows(
        NotFoundException.class, () -> service.getFamilyDetail(new ProductFamilyId("MISSING")));
  }

  @Test
  void explanationDegradesToStaleStoredScoreWhenMlServiceUnavailable() {
    ProductFamilyId fam = new ProductFamilyId("0828047");
    LocalDate wk = LocalDate.of(2020, 5, 25);
    WeeklyRiskScore score = new WeeklyRiskScore(fam, wk, 0.72, 0.31, 1, true, "v2");

    when(store.findActiveModelVersion()).thenReturn(Optional.of("v2"));
    when(store.findStoredReasons(fam, wk, "v2")).thenReturn(List.of());
    when(mlService.explain(fam, wk, 5))
        .thenThrow(new MlServiceUnavailableException("circuit open"));
    when(store.findFamilyTimeline(fam)).thenReturn(List.of(score));

    MlServicePort.ExplanationResult result = service.getExplanation(fam, wk);
    assertTrue(result.stale());
    assertEquals(0.72, result.rawScore(), 1e-9);
  }
}
