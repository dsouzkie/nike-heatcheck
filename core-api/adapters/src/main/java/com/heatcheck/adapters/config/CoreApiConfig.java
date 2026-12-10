package com.heatcheck.adapters.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.adapters.cache.RedisWatchlistCacheAdapter;
import com.heatcheck.adapters.ratelimit.RedisSlidingWindowRateLimiter;
import com.heatcheck.application.port.CacheInvalidationPort;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.port.WatchlistCachePort;
import com.heatcheck.application.ratelimit.InMemoryTokenBucketRateLimiter;
import com.heatcheck.application.service.HeatCheckApplicationService;
import java.time.Clock;
import java.time.Duration;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.core.StringRedisTemplate;

@Configuration
public class CoreApiConfig {

  @Bean
  Clock systemClock() {
    return Clock.systemUTC();
  }

  @Bean
  RateLimiter rateLimiter(
      @Value("${heatcheck.rate-limit.backend:memory}") String backend,
      @Value("${heatcheck.rate-limit.capacity:30}") long capacity,
      @Value("${heatcheck.rate-limit.refill-per-second:1.0}") double refillPerSecond,
      @Value("${heatcheck.rate-limit.window-seconds:60}") long windowSeconds,
      ObjectProvider<StringRedisTemplate> redisProvider,
      Clock clock) {
    if ("redis".equalsIgnoreCase(backend)) {
      StringRedisTemplate redis = redisProvider.getIfAvailable();
      if (redis != null) {
        return new RedisSlidingWindowRateLimiter(redis, capacity, windowSeconds, clock);
      }
    }
    return new InMemoryTokenBucketRateLimiter(capacity, refillPerSecond, clock);
  }

  @Bean
  @ConditionalOnBean(StringRedisTemplate.class)
  RedisWatchlistCacheAdapter redisWatchlistCacheAdapter(
      StringRedisTemplate redis,
      ObjectMapper objectMapper,
      @Value("${heatcheck.cache.watchlist-ttl-seconds:300}") long ttlSeconds) {
    return new RedisWatchlistCacheAdapter(redis, objectMapper, Duration.ofSeconds(ttlSeconds));
  }

  @Bean
  @ConditionalOnMissingBean(CacheInvalidationPort.class)
  CacheInvalidationPort noopCacheInvalidation() {
    return () -> {};
  }

  @Bean
  @ConditionalOnMissingBean(WatchlistCachePort.class)
  WatchlistCachePort noopWatchlistCache() {
    return WatchlistCachePort.noop();
  }

  @Bean
  HeatCheckApplicationService heatCheckApplicationService(
      ScoreStorePort store,
      MlServicePort mlService,
      CacheInvalidationPort cacheInvalidation,
      WatchlistCachePort watchlistCache,
      Clock clock) {
    return new HeatCheckApplicationService(
        store, mlService, cacheInvalidation, watchlistCache, clock);
  }
}
