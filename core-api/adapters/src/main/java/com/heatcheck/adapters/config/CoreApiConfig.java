package com.heatcheck.adapters.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.adapters.cache.RedisWatchlistCacheAdapter;
import com.heatcheck.adapters.llm.OpenAiCompatibleLlmClient;
import com.heatcheck.adapters.llm.RecordReplayLlmClient;
import com.heatcheck.adapters.ratelimit.RedisSlidingWindowRateLimiter;
import com.heatcheck.application.agent.AgentOrchestrator;
import com.heatcheck.application.agent.AgentToolExecutor;
import com.heatcheck.application.agent.NumericGroundingVerifier;
import com.heatcheck.application.port.CacheInvalidationPort;
import com.heatcheck.application.port.LlmClient;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.port.WatchlistCachePort;
import com.heatcheck.application.ratelimit.InMemoryTokenBucketRateLimiter;
import com.heatcheck.application.service.HeatCheckApplicationService;
import java.nio.file.Path;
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

  @Bean
  NumericGroundingVerifier numericGroundingVerifier() {
    return new NumericGroundingVerifier();
  }

  @Bean
  AgentToolExecutor agentToolExecutor(
      HeatCheckApplicationService appService, ScoreStorePort store, MlServicePort mlService) {
    return new AgentToolExecutor(appService, store, mlService);
  }

  @Bean
  @ConditionalOnMissingBean(LlmClient.class)
  LlmClient llmClient(
      @Value("${heatcheck.agent.mode:live}") String mode,
      @Value("${heatcheck.agent.base-url:https://api.openai.com/v1}") String baseUrl,
      @Value("${heatcheck.agent.api-key:}") String apiKey,
      @Value("${heatcheck.agent.timeout-ms:15000}") int timeoutMs,
      @Value("${heatcheck.agent.pricing.input-usd-per-1m:0.15}") double inputUsdPer1M,
      @Value("${heatcheck.agent.pricing.output-usd-per-1m:0.60}") double outputUsdPer1M,
      @Value("${heatcheck.agent.replay-dir:../agent-evals/fixtures/replay}") String replayDir,
      ObjectMapper objectMapper) {
    OpenAiCompatibleLlmClient live =
        new OpenAiCompatibleLlmClient(
            baseUrl, apiKey, timeoutMs, inputUsdPer1M, outputUsdPer1M, objectMapper);
    if ("replay".equalsIgnoreCase(mode)) {
      return new RecordReplayLlmClient(
          RecordReplayLlmClient.Mode.REPLAY, Path.of(replayDir), null, objectMapper);
    }
    if ("record".equalsIgnoreCase(mode)) {
      return new RecordReplayLlmClient(
          RecordReplayLlmClient.Mode.RECORD, Path.of(replayDir), live, objectMapper);
    }
    return live;
  }

  @Bean
  AgentOrchestrator agentOrchestrator(
      LlmClient llmClient,
      AgentToolExecutor toolExecutor,
      NumericGroundingVerifier verifier,
      ScoreStorePort store,
      @Value("${heatcheck.agent.model:gpt-4o-mini-2024-07-18}") String model,
      @Value("${heatcheck.agent.max-iterations:5}") int maxIterations,
      @Value("${heatcheck.agent.max-response-tokens:800}") int maxResponseTokens,
      @Value("${heatcheck.agent.max-tokens-per-request:8000}") int maxTokensPerRequest,
      @Value("${heatcheck.agent.max-cost-usd-per-request:0.05}") double maxCostUsdPerRequest) {
    return new AgentOrchestrator(
        llmClient,
        toolExecutor,
        verifier,
        store,
        new AgentOrchestrator.AgentConfig(
            model, maxIterations, maxResponseTokens, maxTokensPerRequest, maxCostUsdPerRequest));
  }
}
