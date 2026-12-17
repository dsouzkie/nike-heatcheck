package com.heatcheck.domain;

public record Reason(
    String feature, Double value, double contribution, String unit, String direction, String text) {
  public Reason {
    if (feature == null || feature.isBlank()) {
      throw new IllegalArgumentException("feature must not be blank");
    }
    if (text == null || text.isBlank()) {
      throw new IllegalArgumentException("text must not be blank");
    }
  }
}
