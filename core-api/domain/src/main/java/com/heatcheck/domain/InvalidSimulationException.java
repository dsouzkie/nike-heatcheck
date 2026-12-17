package com.heatcheck.domain;

/** Raised when ml-service rejects a what-if edit with HTTP 422 (e.g. outside [p1, p99] bounds). */
public class InvalidSimulationException extends RuntimeException {
  public InvalidSimulationException(String message, Throwable cause) {
    super(message, cause);
  }

  public InvalidSimulationException(String message) {
    super(message);
  }
}
