package com.heatcheck.domain;

/**
 * Placeholder domain value object establishing the pure-Java domain module (expanded in Phase 4).
 */
public record ProductFamilyId(String value) {
  public ProductFamilyId {
    if (value == null || value.isBlank()) {
      throw new IllegalArgumentException("ProductFamilyId must not be blank");
    }
  }
}
