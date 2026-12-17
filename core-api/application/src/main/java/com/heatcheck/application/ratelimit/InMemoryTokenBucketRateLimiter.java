package com.heatcheck.application.ratelimit;

import com.heatcheck.application.port.RateLimiter;
import java.time.Clock;
import java.util.Objects;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Thread-safe, clock-injectable in-memory token bucket implementation of {@link RateLimiter}
 * (ADR-0019).
 */
public class InMemoryTokenBucketRateLimiter implements RateLimiter {

  private final long capacity;
  private final double refillTokensPerSecond;
  private final Clock clock;
  private final ConcurrentHashMap<String, Bucket> buckets = new ConcurrentHashMap<>();

  public InMemoryTokenBucketRateLimiter(long capacity, double refillTokensPerSecond, Clock clock) {
    if (capacity < 1) {
      throw new IllegalArgumentException("capacity must be >= 1");
    }
    if (refillTokensPerSecond <= 0.0) {
      throw new IllegalArgumentException("refillTokensPerSecond must be > 0");
    }
    this.capacity = capacity;
    this.refillTokensPerSecond = refillTokensPerSecond;
    this.clock = Objects.requireNonNull(clock, "clock must not be null");
  }

  @Override
  public RateLimitDecision tryConsume(String key) {
    if (key == null || key.isBlank()) {
      throw new IllegalArgumentException("key must not be blank");
    }
    long nowMillis = clock.millis();
    Bucket bucket = buckets.computeIfAbsent(key, k -> new Bucket(capacity, nowMillis));
    synchronized (bucket) {
      double elapsedSeconds = Math.max(0.0, (nowMillis - bucket.lastRefillMillis) / 1000.0);
      if (elapsedSeconds > 0.0) {
        bucket.tokens = Math.min(capacity, bucket.tokens + elapsedSeconds * refillTokensPerSecond);
        bucket.lastRefillMillis = nowMillis;
      }
      if (bucket.tokens >= 1.0) {
        bucket.tokens -= 1.0;
        return new RateLimitDecision(true, (long) Math.floor(bucket.tokens), 0L);
      }
      double missing = 1.0 - bucket.tokens;
      long retryAfter = Math.max(1L, (long) Math.ceil(missing / refillTokensPerSecond));
      return new RateLimitDecision(false, 0L, retryAfter);
    }
  }

  private static final class Bucket {
    double tokens;
    long lastRefillMillis;

    Bucket(double tokens, long lastRefillMillis) {
      this.tokens = tokens;
      this.lastRefillMillis = lastRefillMillis;
    }
  }
}
