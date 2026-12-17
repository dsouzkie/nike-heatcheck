package com.heatcheck.application.ratelimit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.heatcheck.application.port.RateLimiter;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;

class InMemoryTokenBucketRateLimiterTest {

  private static final class MutableClock extends Clock {
    private final AtomicLong millis;

    MutableClock(long initialMillis) {
      this.millis = new AtomicLong(initialMillis);
    }

    void advanceSeconds(long seconds) {
      millis.addAndGet(seconds * 1000L);
    }

    @Override
    public ZoneId getZone() {
      return ZoneId.of("UTC");
    }

    @Override
    public Clock withZone(ZoneId zone) {
      return this;
    }

    @Override
    public Instant instant() {
      return Instant.ofEpochMilli(millis.get());
    }
  }

  @Test
  void consumesTokensRejectsWhenEmptyAndRefillsWithClock() {
    MutableClock clock = new MutableClock(1_700_000_000_000L);
    InMemoryTokenBucketRateLimiter limiter = new InMemoryTokenBucketRateLimiter(2, 0.5, clock);

    assertTrue(limiter.tryConsume("user-1").allowed());
    assertTrue(limiter.tryConsume("user-1").allowed());
    RateLimiter.RateLimitDecision rejected = limiter.tryConsume("user-1");
    assertFalse(rejected.allowed());
    assertEquals(0L, rejected.remaining());
    assertEquals(2L, rejected.retryAfterSeconds());

    // Advance 2 seconds at 0.5 tokens/sec -> 1 token refilled
    clock.advanceSeconds(2);
    assertTrue(limiter.tryConsume("user-1").allowed());
    assertFalse(limiter.tryConsume("user-1").allowed());
  }

  @Test
  void enforcesExactCapacityUnderConcurrency() throws Exception {
    MutableClock clock = new MutableClock(1_700_000_000_000L);
    InMemoryTokenBucketRateLimiter limiter = new InMemoryTokenBucketRateLimiter(10, 0.01, clock);

    ExecutorService pool = Executors.newFixedThreadPool(8);
    try {
      List<Callable<Boolean>> tasks = new ArrayList<>();
      for (int i = 0; i < 40; i++) {
        tasks.add(() -> limiter.tryConsume("shared-key").allowed());
      }
      List<Future<Boolean>> futures = pool.invokeAll(tasks);
      long allowedCount = 0;
      for (Future<Boolean> f : futures) {
        if (f.get()) {
          allowedCount++;
        }
      }
      assertEquals(10L, allowedCount);
    } finally {
      pool.shutdownNow();
    }
  }
}
