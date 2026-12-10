package com.heatcheck.adapters.messaging;

/**
 * Retryable Kafka consumer error raised when a FlagRaised event arrives before its parent
 * (family_id, week_start, model_version) row has been imported into weekly_scores (ADR-0017).
 */
public class MissingParentScoreException extends RuntimeException {
  public MissingParentScoreException(String message) {
    super(message);
  }
}
