package com.heatcheck.application.service;

import com.heatcheck.application.port.CacheInvalidationPort;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.port.WatchlistCachePort;
import com.heatcheck.domain.Flag;
import com.heatcheck.domain.FlagStatus;
import com.heatcheck.domain.IdempotencyConflictException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.ModelVersion;
import com.heatcheck.domain.NotFoundException;
import com.heatcheck.domain.ProductFamily;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.Simulation;
import com.heatcheck.domain.WeeklyRiskScore;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.LocalDate;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

public class HeatCheckApplicationService {

  private final ScoreStorePort store;
  private final MlServicePort mlService;
  private final CacheInvalidationPort cacheInvalidation;
  private final WatchlistCachePort watchlistCache;
  private final Clock clock;

  public HeatCheckApplicationService(
      ScoreStorePort store,
      MlServicePort mlService,
      CacheInvalidationPort cacheInvalidation,
      Clock clock) {
    this(store, mlService, cacheInvalidation, WatchlistCachePort.noop(), clock);
  }

  public HeatCheckApplicationService(
      ScoreStorePort store,
      MlServicePort mlService,
      CacheInvalidationPort cacheInvalidation,
      WatchlistCachePort watchlistCache,
      Clock clock) {
    this.store = store;
    this.mlService = mlService;
    this.cacheInvalidation = cacheInvalidation;
    this.watchlistCache = watchlistCache;
    this.clock = clock;
  }

  /**
   * Watchlist query: minRisk filters on calibrated_prob; results ordered by rank ASC (ADR-0017).
   * Checks the watchlist cache before querying {@code findLatestScoredWeek()} so default (null
   * week) cache hits perform zero PostgreSQL round-trips (Phase 7b JFR bottleneck fix).
   */
  public WatchlistPage getWatchlist(LocalDate requestedWeek, double minRisk, int page, int size) {
    Optional<WatchlistPage> cached = watchlistCache.get(requestedWeek, minRisk, page, size);
    if (cached.isPresent()) {
      return cached.get();
    }
    LocalDate week =
        requestedWeek != null
            ? requestedWeek
            : store
                .findLatestScoredWeek()
                .orElseThrow(() -> new NotFoundException("No weekly scores available yet"));
    String modelVersion =
        store
            .findActiveModelVersion()
            .orElseThrow(() -> new NotFoundException("No active model version found"));
    List<ScoreStorePort.WatchlistRow> rows =
        store.queryWatchlist(week, modelVersion, minRisk, page, size);
    long total = store.countWatchlist(week, modelVersion, minRisk);
    WatchlistPage result = new WatchlistPage(week, modelVersion, page, size, total, rows);
    watchlistCache.put(requestedWeek, minRisk, page, size, result);
    return result;
  }

  public FamilyDetail getFamilyDetail(ProductFamilyId familyId) {
    ProductFamily family =
        store
            .findFamily(familyId)
            .orElseThrow(() -> new NotFoundException("Family not found: " + familyId.value()));
    List<WeeklyRiskScore> timeline = store.findFamilyTimeline(familyId);
    return new FamilyDetail(family, timeline);
  }

  public MlServicePort.ExplanationResult getExplanation(
      ProductFamilyId familyId, LocalDate weekStart) {
    String modelVersion = store.findActiveModelVersion().orElse("unknown");
    List<Reason> stored = store.findStoredReasons(familyId, weekStart, modelVersion);
    if (!stored.isEmpty()) {
      WeeklyRiskScore match =
          store.findFamilyTimeline(familyId).stream()
              .filter(s -> s.weekStart().equals(weekStart))
              .findFirst()
              .orElseThrow(
                  () ->
                      new NotFoundException(
                          "No score for family " + familyId.value() + " at " + weekStart));
      return new MlServicePort.ExplanationResult(
          match.rawScore(), match.calibratedProb(), match.modelVersion(), stored, false);
    }
    try {
      return mlService.explain(familyId, weekStart, 5);
    } catch (MlServiceUnavailableException ex) {
      // Degrade gracefully: serve last stored weekly score marked stale=true (ADR-0020)
      List<WeeklyRiskScore> timeline = store.findFamilyTimeline(familyId);
      Optional<WeeklyRiskScore> fallback =
          timeline.stream()
              .filter(s -> s.weekStart().equals(weekStart))
              .findFirst()
              .or(() -> timeline.stream().findFirst());
      if (fallback.isPresent()) {
        WeeklyRiskScore last = fallback.get();
        List<Reason> lastReasons =
            store.findStoredReasons(familyId, last.weekStart(), last.modelVersion());
        return new MlServicePort.ExplanationResult(
            last.rawScore(), last.calibratedProb(), last.modelVersion(), lastReasons, true);
      }
      throw ex;
    }
  }

  public Flag updateFlag(UUID flagId, FlagStatus nextStatus, String note, String actor) {
    Flag existing =
        store
            .findFlagById(flagId)
            .orElseThrow(() -> new NotFoundException("Flag not found: " + flagId));
    Flag updated = existing.transitionTo(nextStatus, note, actor, clock.instant());
    store.saveFlag(updated, actor, "FLAG_STATUS_CHANGED", "Status -> " + nextStatus);
    cacheInvalidation.invalidateWatchlist();
    return updated;
  }

  public Simulation runSimulation(
      String idempotencyKey,
      ProductFamilyId familyId,
      LocalDate weekStart,
      List<MlServicePort.FeatureEditCommand> edits) {
    if (idempotencyKey == null || idempotencyKey.isBlank()) {
      throw new IllegalArgumentException("Idempotency-Key header is required");
    }
    String requestHash = hashSimulationRequest(familyId, weekStart, edits);
    Optional<Simulation> existing = store.findSimulationByIdempotencyKey(idempotencyKey);
    if (existing.isPresent()) {
      Simulation prev = existing.get();
      if (!prev.requestHash().equals(requestHash)) {
        throw new IdempotencyConflictException(
            "Idempotency-Key '" + idempotencyKey + "' was already used with a different payload");
      }
      return prev;
    }

    MlServicePort.WhatIfResult result = mlService.whatIf(familyId, weekStart, edits);
    Simulation sim =
        new Simulation(
            UUID.randomUUID(),
            idempotencyKey,
            requestHash,
            familyId,
            weekStart,
            result.baselineRawScore(),
            result.baselineCalibratedProb(),
            result.counterfactualRawScore(),
            result.counterfactualCalibratedProb(),
            result.modelVersion(),
            result.rawResponseJson(),
            clock.instant());
    store.saveSimulation(sim);
    return sim;
  }

  public int importWeeklyScores(
      String modelVersion, LocalDate dataCutoff, List<WeeklyRiskScore> scores) {
    if (scores.isEmpty()) {
      return 0;
    }
    store.upsertModelVersion(new ModelVersion(modelVersion, dataCutoff, true, clock.instant()));
    int count = store.batchUpsertWeeklyScores(scores);
    cacheInvalidation.invalidateWatchlist();
    return count;
  }

  public void completeScoringRun() {
    cacheInvalidation.invalidateWatchlist();
  }

  public static String hashSimulationRequest(
      ProductFamilyId familyId, LocalDate weekStart, List<MlServicePort.FeatureEditCommand> edits) {
    StringBuilder sb = new StringBuilder();
    sb.append(familyId.value()).append('|').append(weekStart).append('|');
    for (MlServicePort.FeatureEditCommand e : edits) {
      sb.append(e.feature()).append(':').append(e.mode()).append(':').append(e.value()).append(';');
    }
    try {
      MessageDigest md = MessageDigest.getInstance("SHA-256");
      return HexFormat.of().formatHex(md.digest(sb.toString().getBytes(StandardCharsets.UTF_8)));
    } catch (NoSuchAlgorithmException ex) {
      throw new IllegalStateException("SHA-256 unavailable", ex);
    }
  }

  public record WatchlistPage(
      LocalDate weekStart,
      String modelVersion,
      int page,
      int size,
      long totalElements,
      List<ScoreStorePort.WatchlistRow> items) {}

  public record FamilyDetail(ProductFamily family, List<WeeklyRiskScore> timeline) {}
}
