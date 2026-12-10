package com.heatcheck.application.port;

import com.heatcheck.domain.Flag;
import com.heatcheck.domain.ModelVersion;
import com.heatcheck.domain.ProductFamily;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.Simulation;
import com.heatcheck.domain.WeeklyRiskScore;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface ScoreStorePort {

  Optional<LocalDate> findLatestScoredWeek();

  Optional<String> findActiveModelVersion();

  List<WatchlistRow> queryWatchlist(
      LocalDate weekStart, String modelVersion, double minRisk, int page, int size);

  long countWatchlist(LocalDate weekStart, String modelVersion, double minRisk);

  Optional<ProductFamily> findFamily(ProductFamilyId familyId);

  List<WeeklyRiskScore> findFamilyTimeline(ProductFamilyId familyId);

  List<Reason> findStoredReasons(
      ProductFamilyId familyId, LocalDate weekStart, String modelVersion);

  Optional<Flag> findFlagById(UUID flagId);

  void saveFlag(Flag flag, String actor, String action, String detail);

  Optional<Simulation> findSimulationByIdempotencyKey(String idempotencyKey);

  void saveSimulation(Simulation simulation);

  void upsertModelVersion(ModelVersion modelVersion);

  int batchUpsertWeeklyScores(List<WeeklyRiskScore> scores);

  /**
   * Reconciliation query (ADR-0017): returns flagged weekly_scores rows for {@code weekStart} that
   * do not yet have a corresponding row in {@code flags}.
   */
  List<UnreconciledFlag> findUnreconciledFlags(LocalDate weekStart);

  boolean weeklyScoreExists(ProductFamilyId familyId, LocalDate weekStart, String modelVersion);

  /**
   * Idempotently persists a flag and its top SHAP reasons from a {@code FlagRaised} event. Never
   * resets an {@code ACKNOWLEDGED}, {@code DISMISSED}, or {@code RESOLVED} flag back to {@code
   * NEW}.
   */
  void upsertFlagFromEvent(
      UUID eventId,
      ProductFamilyId familyId,
      LocalDate weekStart,
      String modelVersion,
      List<Reason> reasons,
      java.time.Instant processedAt);

  record UnreconciledFlag(
      ProductFamilyId familyId, LocalDate weekStart, String modelVersion, int rank) {}

  record WatchlistRow(
      ProductFamilyId familyId,
      String familyName,
      String productType,
      LocalDate weekStart,
      double rawScore,
      double calibratedProb,
      int rank,
      boolean isFlagged,
      String modelVersion,
      String flagStatus,
      UUID flagId) {}
}
