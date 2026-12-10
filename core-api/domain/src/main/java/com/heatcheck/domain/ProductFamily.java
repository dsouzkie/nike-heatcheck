package com.heatcheck.domain;

import java.util.Objects;

public record ProductFamily(
    ProductFamilyId id, String name, String productType, String department) {
  public ProductFamily {
    Objects.requireNonNull(id, "id must not be null");
    if (name == null || name.isBlank()) {
      throw new IllegalArgumentException("name must not be blank");
    }
  }
}
