package com.heatcheck.domain;

public class InvalidTransitionException extends RuntimeException {
  public InvalidTransitionException(String message) {
    super(message);
  }
}
