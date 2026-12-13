package com.heatcheck.adapters.cache;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.CacheInvalidationPort;
import com.heatcheck.application.port.WatchlistCachePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import java.time.Duration;
import java.time.LocalDate;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;

/**
 * Redis-backed watchlist cache using O(1) epoch-versioned keys with explicit TTL (ADR-0020).
 * Degrades gracefully to cache miss if Redis is temporarily unavailable.
 */
public class RedisWatchlistCacheAdapter implements WatchlistCachePort, CacheInvalidationPort {

  private static final Logger log = LoggerFactory.getLogger(RedisWatchlistCacheAdapter.class);
  private static final String EPOCH_KEY = "heatcheck:watchlist:epoch";

  private final StringRedisTemplate redis;
  private final ObjectMapper objectMapper;
  private final Duration ttl;

  public RedisWatchlistCacheAdapter(
      StringRedisTemplate redis, ObjectMapper objectMapper, Duration ttl) {
    this.redis = redis;
    this.objectMapper = objectMapper;
    this.ttl = ttl;
  }

  private String currentEpoch() {
    String val = redis.opsForValue().get(EPOCH_KEY);
    return val != null ? val : "0";
  }

  private String key(LocalDate weekStart, double minRisk, int page, int size) {
    String weekKey = weekStart != null ? weekStart.toString() : "latest";
    return "heatcheck:watchlist:v"
        + currentEpoch()
        + ":"
        + weekKey
        + ":"
        + minRisk
        + ":"
        + page
        + ":"
        + size;
  }

  @Override
  public Optional<HeatCheckApplicationService.WatchlistPage> get(
      LocalDate weekStart, double minRisk, int page, int size) {
    try {
      String raw = redis.opsForValue().get(key(weekStart, minRisk, page, size));
      if (raw == null) {
        return Optional.empty();
      }
      return Optional.of(
          objectMapper.readValue(raw, HeatCheckApplicationService.WatchlistPage.class));
    } catch (Exception ex) {
      log.warn("Redis watchlist cache GET failed; falling back to database: {}", ex.getMessage());
      return Optional.empty();
    }
  }

  @Override
  public void put(
      LocalDate weekStart,
      double minRisk,
      int page,
      int size,
      HeatCheckApplicationService.WatchlistPage value) {
    try {
      String json = objectMapper.writeValueAsString(value);
      redis.opsForValue().set(key(weekStart, minRisk, page, size), json, ttl);
    } catch (Exception ex) {
      log.warn("Redis watchlist cache PUT failed: {}", ex.getMessage());
    }
  }

  @Override
  public void invalidateWatchlist() {
    try {
      redis.opsForValue().increment(EPOCH_KEY);
    } catch (Exception ex) {
      log.warn("Redis watchlist cache invalidation failed: {}", ex.getMessage());
    }
  }
}
