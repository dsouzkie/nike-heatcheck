package com.heatcheck.adapters.ratelimit;

import com.heatcheck.application.port.RateLimiter;
import java.time.Clock;
import java.util.List;
import java.util.UUID;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;

/**
 * Atomic Redis sliding-window implementation of {@link RateLimiter} using a Lua script over a
 * sorted set (ADR-0019).
 */
public class RedisSlidingWindowRateLimiter implements RateLimiter {

  private static final DefaultRedisScript<List> SLIDING_WINDOW_SCRIPT =
      new DefaultRedisScript<>(
          """
          local key = KEYS[1]
          local now = tonumber(ARGV[1])
          local window_ms = tonumber(ARGV[2])
          local limit = tonumber(ARGV[3])
          local member = ARGV[4]
          redis.call('ZREMRANGEBYSCORE', key, 0, now - window_ms)
          local count = redis.call('ZCARD', key)
          if count < limit then
            redis.call('ZADD', key, now, member)
            redis.call('PEXPIRE', key, window_ms)
            return {1, limit - count - 1, 0}
          else
            local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
            local retry_ms = window_ms
            if oldest[2] then
              retry_ms = math.max(1000, window_ms - (now - tonumber(oldest[2])))
            end
            return {0, 0, math.ceil(retry_ms / 1000)}
          end
          """,
          List.class);

  private final StringRedisTemplate redis;
  private final long limit;
  private final long windowSeconds;
  private final Clock clock;

  public RedisSlidingWindowRateLimiter(
      StringRedisTemplate redis, long limit, long windowSeconds, Clock clock) {
    this.redis = redis;
    this.limit = limit;
    this.windowSeconds = windowSeconds;
    this.clock = clock;
  }

  @Override
  @SuppressWarnings("unchecked")
  public RateLimitDecision tryConsume(String key) {
    String redisKey = "heatcheck:rl:" + key;
    long nowMs = clock.millis();
    List<Long> res =
        redis.execute(
            SLIDING_WINDOW_SCRIPT,
            List.of(redisKey),
            String.valueOf(nowMs),
            String.valueOf(windowSeconds * 1000L),
            String.valueOf(limit),
            nowMs + "-" + UUID.randomUUID());
    if (res == null || res.size() < 3) {
      return new RateLimitDecision(true, limit, 0L);
    }
    boolean allowed = res.get(0) == 1L;
    return new RateLimitDecision(allowed, res.get(1), res.get(2));
  }
}
