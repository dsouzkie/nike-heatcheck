package com.heatcheck.application.port;

public interface RateLimiter {
  RateLimitDecision tryConsume(String key);

  record RateLimitDecision(boolean allowed, long remaining, long retryAfterSeconds) {}
}
