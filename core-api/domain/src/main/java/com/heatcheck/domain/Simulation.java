package com.heatcheck.domain;

import java.time.Instant;
import java.time.LocalDate;
import java.util.Objects;
import java.util.UUID;

public record Simulation(
    UUID id,
    String idempotencyKey,
    String requestHash,
    ProductFamilyId familyId,
    LocalDate weekStart,
    double baselineRawScore,
    double baselineCalibratedProb,
    double counterfactualRawScore,
    double counterfactualCalibratedProb,
    String modelVersion,
    String responseJson,
    Instant createdAt) {
  public Simulation {
    Objects.requireNonNull(id, "id must not be null");
    Objects.requireNonNull(familyId, "familyId must not be null");
    Objects.requireNonNull(weekStart, "weekStart must not be null");
    Objects.requireNonNull(createdAt, "createdAt must not be null");
    if (idempotencyKey == null || idempotencyKey.isBlank()) {
      throw new IllegalArgumentException("idempotencyKey must not be blank");
    }
    if (requestHash == null || requestHash.isBlank()) {
      throw new IllegalArgumentException("requestHash must not be blank");
    }
  }
}
