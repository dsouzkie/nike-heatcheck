package com.heatcheck.adapters.ratelimit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.heatcheck.application.port.RateLimiter;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;

class RedisSlidingWindowRateLimiterTest {

  @Test
  @SuppressWarnings("unchecked")
  void mapsLuaScriptAllowAndRejectDecisions() {
    StringRedisTemplate redis = mock(StringRedisTemplate.class);
    Clock clock = Clock.fixed(Instant.parse("2020-05-25T10:00:00Z"), ZoneOffset.UTC);
    RedisSlidingWindowRateLimiter limiter = new RedisSlidingWindowRateLimiter(redis, 5, 60, clock);

    when(redis.execute(any(RedisScript.class), anyList(), any(), any(), any(), any()))
        .thenReturn(List.of(1L, 4L, 0L))
        .thenReturn(List.of(0L, 0L, 12L));

    RateLimiter.RateLimitDecision allowed = limiter.tryConsume("sim:alice");
    assertTrue(allowed.allowed());
    assertEquals(4L, allowed.remaining());

    RateLimiter.RateLimitDecision blocked = limiter.tryConsume("sim:alice");
    assertFalse(blocked.allowed());
    assertEquals(12L, blocked.retryAfterSeconds());
  }
}
