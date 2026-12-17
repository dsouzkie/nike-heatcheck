package com.heatcheck.adapters.messaging;

/** Non-retryable Kafka message error (poison pill or unsupported major schema_version -> DLT). */
public class NonRetryableFlagEventException extends RuntimeException {
  public NonRetryableFlagEventException(String message) {
    super(message);
  }

  public NonRetryableFlagEventException(String message, Throwable cause) {
    super(message, cause);
  }
}
