package com.heatcheck.adapters.cache;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.heatcheck.adapters.ratelimit.RedisSlidingWindowRateLimiter;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.ProductFamilyId;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class RedisIntegrationTest {

  @Container
  static GenericContainer<?> redisContainer =
      new GenericContainer<>(DockerImageName.parse("redis:7-alpine")).withExposedPorts(6379);

  private static LettuceConnectionFactory connectionFactory;
  private static StringRedisTemplate redisTemplate;

  @BeforeAll
  static void setUpRedis() {
    connectionFactory =
        new LettuceConnectionFactory(redisContainer.getHost(), redisContainer.getMappedPort(6379));
    connectionFactory.afterPropertiesSet();
    redisTemplate = new StringRedisTemplate(connectionFactory);
    redisTemplate.afterPropertiesSet();
  }

  @AfterAll
  static void tearDownRedis() {
    if (connectionFactory != null) {
      connectionFactory.destroy();
    }
  }

  @Test
  void watchlistCacheHandlesMissHitAndScoringRunInvalidation() {
    ObjectMapper mapper = new ObjectMapper().registerModule(new JavaTimeModule());
    RedisWatchlistCacheAdapter cache =
        new RedisWatchlistCacheAdapter(redisTemplate, mapper, Duration.ofSeconds(120));

    ScoreStorePort store = mock(ScoreStorePort.class);
    MlServicePort mlService = mock(MlServicePort.class);
    LocalDate week = LocalDate.of(2020, 5, 25);
    ScoreStorePort.WatchlistRow row =
        new ScoreStorePort.WatchlistRow(
            new ProductFamilyId("0828047"),
            "Family 0828047",
            "Trousers",
            week,
            0.72,
            0.31,
            1,
            true,
            "lgbm-oof-sigmoid-v2",
            "NEW",
            null);
    when(store.findActiveModelVersion()).thenReturn(Optional.of("lgbm-oof-sigmoid-v2"));
    when(store.queryWatchlist(week, "lgbm-oof-sigmoid-v2", 0.0, 0, 50)).thenReturn(List.of(row));
    when(store.countWatchlist(week, "lgbm-oof-sigmoid-v2", 0.0)).thenReturn(1L);

    HeatCheckApplicationService service =
        new HeatCheckApplicationService(store, mlService, cache, cache, Clock.systemUTC());

    // 1. Cache MISS -> hits ScoreStorePort once
    HeatCheckApplicationService.WatchlistPage p1 = service.getWatchlist(week, 0.0, 0, 50);
    assertEquals(1, p1.items().size());
    verify(store, times(1)).queryWatchlist(week, "lgbm-oof-sigmoid-v2", 0.0, 0, 50);

    // 2. Cache HIT -> ScoreStorePort still called only once
    HeatCheckApplicationService.WatchlistPage p2 = service.getWatchlist(week, 0.0, 0, 50);
    assertEquals("0828047", p2.items().getFirst().familyId().value());
    verify(store, times(1)).queryWatchlist(week, "lgbm-oof-sigmoid-v2", 0.0, 0, 50);

    // 3. Scoring-run completion invalidates cache -> next call hits ScoreStorePort again
    service.completeScoringRun();
    HeatCheckApplicationService.WatchlistPage p3 = service.getWatchlist(week, 0.0, 0, 50);
    assertEquals(1, p3.items().size());
    verify(store, times(2)).queryWatchlist(week, "lgbm-oof-sigmoid-v2", 0.0, 0, 50);
  }

  @Test
  void redisSlidingWindowRateLimiterEnforcesExactLimitUnderConcurrency() throws Exception {
    RedisSlidingWindowRateLimiter limiter =
        new RedisSlidingWindowRateLimiter(redisTemplate, 10, 60, Clock.systemUTC());

    ExecutorService pool = Executors.newFixedThreadPool(8);
    try {
      List<Callable<Boolean>> tasks = new ArrayList<>();
      for (int i = 0; i < 40; i++) {
        tasks.add(() -> limiter.tryConsume("concurrent-redis-user").allowed());
      }
      List<Future<Boolean>> futures = pool.invokeAll(tasks);
      long allowed = 0;
      for (Future<Boolean> f : futures) {
        if (f.get()) {
          allowed++;
        }
      }
      assertEquals(10L, allowed, "Exactly 10 of 40 concurrent requests must be allowed");
      assertTrue(!limiter.tryConsume("concurrent-redis-user").allowed());
    } finally {
      pool.shutdownNow();
    }
  }
}
