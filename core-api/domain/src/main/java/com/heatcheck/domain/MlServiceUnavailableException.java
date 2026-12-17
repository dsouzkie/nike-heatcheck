package com.heatcheck.domain;

/** Raised when ml-service is unreachable, times out, or its circuit breaker is open. */
public class MlServiceUnavailableException extends RuntimeException {
  public MlServiceUnavailableException(String message, Throwable cause) {
    super(message, cause);
  }

  public MlServiceUnavailableException(String message) {
    super(message);
  }
}
