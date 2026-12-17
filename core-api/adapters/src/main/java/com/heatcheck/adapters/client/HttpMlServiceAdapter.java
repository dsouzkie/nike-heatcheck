package com.heatcheck.adapters.client;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.adapters.observability.TraceContextFilter;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.circuitbreaker.internal.CircuitBreakerStateMachine;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;

/**
 * HTTP client calling ml-service /explain and /whatif using (family_id, week) DTOs (ADR-0014) with
 * explicit timeouts, jittered retries, and a Resilience4j circuit breaker (ADR-0020).
 */
@Component
public class HttpMlServiceAdapter implements MlServicePort {

  private final RestClient restClient;
  private final ObjectMapper objectMapper;
  private final CircuitBreaker circuitBreaker;
  private final Retry retry;

  @Autowired
  public HttpMlServiceAdapter(
      @Value("${heatcheck.ml-service.base-url:http://localhost:8001}") String baseUrl,
      @Value("${heatcheck.ml-service.connect-timeout-ms:2000}") int connectTimeoutMs,
      @Value("${heatcheck.ml-service.read-timeout-ms:3000}") int readTimeoutMs,
      @Value("${heatcheck.ml-service.retry-max-attempts:3}") int retryMaxAttempts,
      @Value("${heatcheck.ml-service.retry-initial-wait-ms:100}") long retryInitialWaitMs,
      @Value("${heatcheck.ml-service.cb-sliding-window-size:6}") int cbWindowSize,
      @Value("${heatcheck.ml-service.cb-failure-rate-threshold:50.0}") float cbFailureRate,
      @Value("${heatcheck.ml-service.cb-wait-open-ms:10000}") long cbWaitOpenMs,
      @Value("${heatcheck.ml-service.cb-half-open-calls:2}") int cbHalfOpenCalls,
      ObjectMapper objectMapper) {
    this(
        baseUrl,
        connectTimeoutMs,
        readTimeoutMs,
        retryMaxAttempts,
        retryInitialWaitMs,
        cbWindowSize,
        cbFailureRate,
        cbWaitOpenMs,
        cbHalfOpenCalls,
        objectMapper,
        null);
  }

  public HttpMlServiceAdapter(
      String baseUrl,
      int connectTimeoutMs,
      int readTimeoutMs,
      int retryMaxAttempts,
      long retryInitialWaitMs,
      int cbWindowSize,
      float cbFailureRate,
      long cbWaitOpenMs,
      int cbHalfOpenCalls,
      ObjectMapper objectMapper,
      Clock clock) {
    SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
    factory.setConnectTimeout(Duration.ofMillis(connectTimeoutMs));
    factory.setReadTimeout(Duration.ofMillis(readTimeoutMs));
    this.restClient =
        RestClient.builder()
            .baseUrl(baseUrl)
            .requestFactory(factory)
            .requestInterceptor(
                (req, body, execution) -> {
                  req.getHeaders()
                      .set(
                          TraceContextFilter.TRACEPARENT_HEADER,
                          TraceContextFilter.currentTraceparent());
                  return execution.execute(req, body);
                })
            .build();
    this.objectMapper = objectMapper;

    CircuitBreakerConfig.Builder cbBuilder =
        CircuitBreakerConfig.custom()
            .slidingWindowType(CircuitBreakerConfig.SlidingWindowType.COUNT_BASED)
            .slidingWindowSize(cbWindowSize)
            .minimumNumberOfCalls(cbWindowSize)
            .failureRateThreshold(cbFailureRate)
            .waitDurationInOpenState(Duration.ofMillis(cbWaitOpenMs))
            .permittedNumberOfCallsInHalfOpenState(cbHalfOpenCalls)
            .automaticTransitionFromOpenToHalfOpenEnabled(false)
            .ignoreExceptions(HttpClientErrorException.class);
    if (clock != null) {
      // Test constructor: deterministic clock injection without Thread.sleep
      cbBuilder.currentTimestampFunction(c -> clock.millis(), TimeUnit.MILLISECONDS);
      this.circuitBreaker = new CircuitBreakerStateMachine("ml-service", cbBuilder.build(), clock);
    } else {
      // Production constructor: monotonic System.nanoTime() immune to NTP/WSL2 wall-clock jumps
      this.circuitBreaker = CircuitBreaker.of("ml-service", cbBuilder.build());
    }

    RetryConfig retryConfig =
        RetryConfig.custom()
            .maxAttempts(retryMaxAttempts)
            .intervalFunction(
                IntervalFunction.ofExponentialRandomBackoff(
                    Duration.ofMillis(retryInitialWaitMs), 2.0, 0.5))
            .ignoreExceptions(HttpClientErrorException.class, CallNotPermittedException.class)
            .build();
    this.retry = Retry.of("ml-service", retryConfig);
  }

  public CircuitBreaker circuitBreaker() {
    return circuitBreaker;
  }

  private <T> T executeResilient(String operation, Supplier<T> call) {
    Supplier<T> withCb = CircuitBreaker.decorateSupplier(circuitBreaker, call);
    Supplier<T> withRetry = Retry.decorateSupplier(retry, withCb);
    try {
      return withRetry.get();
    } catch (HttpClientErrorException ex) {
      if (ex.getStatusCode().value() == 422) {
        throw new InvalidSimulationException(
            "ml-service rejected " + operation + " (422): " + ex.getResponseBodyAsString(), ex);
      }
      throw new IllegalArgumentException(
          "ml-service rejected " + operation + " with HTTP " + ex.getStatusCode().value(), ex);
    } catch (CallNotPermittedException ex) {
      throw new MlServiceUnavailableException(
          "ml-service circuit breaker is OPEN for " + operation, ex);
    } catch (Exception ex) {
      throw new MlServiceUnavailableException(
          "ml-service call failed for " + operation + ": " + ex.getMessage(), ex);
    }
  }

  @Override
  public ExplanationResult explain(ProductFamilyId familyId, LocalDate weekStart, int topK) {
    MlExplainRequest req = new MlExplainRequest(familyId.value(), weekStart.toString(), topK);
    MlExplainResponse resp =
        executeResilient(
            "/explain",
            () ->
                restClient
                    .post()
                    .uri("/explain")
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(req)
                    .retrieve()
                    .body(MlExplainResponse.class));
    if (resp == null) {
      throw new MlServiceUnavailableException("Empty response from ml-service /explain");
    }
    List<Reason> reasons =
        resp.reasons().stream()
            .map(
                r ->
                    new Reason(
                        r.feature(),
                        r.value(),
                        r.contribution(),
                        r.unit(),
                        r.direction(),
                        r.text()))
            .toList();
    return new ExplanationResult(
        resp.raw_score(), resp.calibrated_prob(), resp.model_version(), reasons, false);
  }

  @Override
  public WhatIfResult whatIf(
      ProductFamilyId familyId, LocalDate weekStart, List<FeatureEditCommand> edits) {
    List<MlFeatureEdit> mlEdits =
        edits.stream().map(e -> new MlFeatureEdit(e.feature(), e.mode(), e.value())).toList();
    MlWhatIfRequest req = new MlWhatIfRequest(familyId.value(), weekStart.toString(), mlEdits);
    MlWhatIfResponse resp =
        executeResilient(
            "/whatif",
            () ->
                restClient
                    .post()
                    .uri("/whatif")
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(req)
                    .retrieve()
                    .body(MlWhatIfResponse.class));
    if (resp == null) {
      throw new MlServiceUnavailableException("Empty response from ml-service /whatif");
    }
    String rawJson;
    try {
      rawJson = objectMapper.writeValueAsString(resp);
    } catch (Exception ex) {
      rawJson = "{}";
    }
    return new WhatIfResult(
        resp.baseline_raw_score(),
        resp.baseline_calibrated_prob(),
        resp.counterfactual_raw_score(),
        resp.counterfactual_calibrated_prob(),
        resp.delta_raw_score(),
        resp.delta_calibrated_prob(),
        resp.model_version(),
        resp.disclaimer(),
        rawJson);
  }

  public record MlExplainRequest(String family_id, String week, int top_k) {}

  public record MlReasonDto(
      String feature,
      Double value,
      double contribution,
      String unit,
      String direction,
      String text) {}

  public record MlExplainResponse(
      String family_id,
      String week,
      String model_version,
      double raw_score,
      double calibrated_prob,
      List<MlReasonDto> reasons) {}

  public record MlFeatureEdit(String feature, String mode, double value) {}

  public record MlWhatIfRequest(String family_id, String week, List<MlFeatureEdit> edits) {}

  public record MlWhatIfResponse(
      String family_id,
      String week,
      String model_version,
      double baseline_raw_score,
      double baseline_calibrated_prob,
      double counterfactual_raw_score,
      double counterfactual_calibrated_prob,
      double delta_raw_score,
      double delta_calibrated_prob,
      List<Map<String, Object>> applied_edits,
      String disclaimer) {}
}
