package com.heatcheck.domain;

import java.time.LocalDate;
import java.util.Objects;

public record WeeklyRiskScore(
    ProductFamilyId familyId,
    LocalDate weekStart,
    double rawScore,
    double calibratedProb,
    int rank,
    boolean isFlagged,
    String modelVersion) {
  public WeeklyRiskScore {
    Objects.requireNonNull(familyId, "familyId must not be null");
    Objects.requireNonNull(weekStart, "weekStart must not be null");
    if (rawScore < 0.0 || rawScore > 1.0) {
      throw new IllegalArgumentException("rawScore must be in [0, 1]");
    }
    if (calibratedProb < 0.0 || calibratedProb > 1.0) {
      throw new IllegalArgumentException("calibratedProb must be in [0, 1]");
    }
    if (rank < 1) {
      throw new IllegalArgumentException("rank must be >= 1");
    }
    if (modelVersion == null || modelVersion.isBlank()) {
      throw new IllegalArgumentException("modelVersion must not be blank");
    }
  }
}
