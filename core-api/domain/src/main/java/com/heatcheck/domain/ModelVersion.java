package com.heatcheck.domain;

import java.time.Instant;
import java.time.LocalDate;
import java.util.Objects;

public record ModelVersion(
    String version, LocalDate dataCutoff, boolean active, Instant createdAt) {
  public ModelVersion {
    if (version == null || version.isBlank()) {
      throw new IllegalArgumentException("version must not be blank");
    }
    Objects.requireNonNull(createdAt, "createdAt must not be null");
  }
}
