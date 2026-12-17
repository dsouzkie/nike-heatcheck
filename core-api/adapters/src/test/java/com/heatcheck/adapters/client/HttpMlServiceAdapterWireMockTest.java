package com.heatcheck.adapters.client;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.postRequestedFor;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.wireMockConfig;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.tomakehurst.wiremock.junit5.WireMockExtension;
import com.github.tomakehurst.wiremock.stubbing.Scenario;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.WeeklyRiskScore;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;

class HttpMlServiceAdapterWireMockTest {

  @RegisterExtension
  static WireMockExtension wm =
      WireMockExtension.newInstance().options(wireMockConfig().dynamicPort()).build();

  @BeforeEach
  void resetWireMock() {
    wm.resetAll();
  }

  private static final class MutableClock extends Clock {
    private final AtomicLong epochMillis;

    MutableClock(long initialMillis) {
      this.epochMillis = new AtomicLong(initialMillis);
    }

    void advanceMillis(long deltaMs) {
      epochMillis.addAndGet(deltaMs);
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
      return Instant.ofEpochMilli(epochMillis.get());
    }
  }

  private static final String EXPLAIN_OK_JSON =
      """
      {
        "family_id": "0828047",
        "week": "2020-05-25",
        "model_version": "lgbm-oof-sigmoid-v2",
        "raw_score": 0.72,
        "calibrated_prob": 0.31,
        "reasons": [
          {
            "feature": "velocity_ratio",
            "value": 0.65,
            "contribution": 0.24,
            "unit": "log-odds",
            "direction": "increases_risk",
            "text": "Sales velocity dropped"
          }
        ]
      }
      """;

  private HttpMlServiceAdapter newAdapter(
      int readTimeoutMs,
      int retryMaxAttempts,
      int cbWindowSize,
      long cbWaitOpenMs,
      int cbHalfOpenCalls,
      Clock clock) {
    return new HttpMlServiceAdapter(
        wm.baseUrl(),
        500,
        readTimeoutMs,
        retryMaxAttempts,
        10L,
        cbWindowSize,
        50.0f,
        cbWaitOpenMs,
        cbHalfOpenCalls,
        new ObjectMapper(),
        clock);
  }

  @Test
  void retriesWithJitterAndSucceedsOnThirdAttempt() {
    wm.stubFor(
        post(urlEqualTo("/explain"))
            .inScenario("transient-503")
            .whenScenarioStateIs(Scenario.STARTED)
            .willReturn(aResponse().withStatus(503))
            .willSetStateTo("attempt-2"));
    wm.stubFor(
        post(urlEqualTo("/explain"))
            .inScenario("transient-503")
            .whenScenarioStateIs("attempt-2")
            .willReturn(aResponse().withStatus(503))
            .willSetStateTo("attempt-3"));
    wm.stubFor(
        post(urlEqualTo("/explain"))
            .inScenario("transient-503")
            .whenScenarioStateIs("attempt-3")
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(EXPLAIN_OK_JSON)));

    HttpMlServiceAdapter adapter = newAdapter(1500, 3, 10, 10_000L, 2, Clock.systemUTC());
    MlServicePort.ExplanationResult result =
        adapter.explain(new ProductFamilyId("0828047"), LocalDate.of(2020, 5, 25), 3);

    assertFalse(result.stale());
    assertEquals(0.72, result.rawScore(), 1e-9);
    wm.verify(3, postRequestedFor(urlEqualTo("/explain")));
  }

  @Test
  void timeoutTriggersMlServiceUnavailableException() {
    wm.stubFor(
        post(urlEqualTo("/explain"))
            .willReturn(
                aResponse()
                    .withFixedDelay(250)
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(EXPLAIN_OK_JSON)));

    HttpMlServiceAdapter adapter = newAdapter(100, 2, 10, 10_000L, 2, Clock.systemUTC());
    assertThrows(
        MlServiceUnavailableException.class,
        () -> adapter.explain(new ProductFamilyId("0828047"), LocalDate.of(2020, 5, 25), 3));
    wm.verify(2, postRequestedFor(urlEqualTo("/explain")));
  }

  @Test
  void http422OutOfRangeWhatIfIsNotRetriedAndDoesNotCountAgainstCircuitBreaker() {
    wm.stubFor(
        post(urlEqualTo("/whatif"))
            .willReturn(
                aResponse()
                    .withStatus(422)
                    .withHeader("Content-Type", "application/json")
                    .withBody("{\"detail\":\"Edited value 9999.0 outside [p1, p99] bounds\"}")));

    HttpMlServiceAdapter adapter = newAdapter(1000, 3, 2, 10_000L, 2, Clock.systemUTC());
    ProductFamilyId fid = new ProductFamilyId("0828047");
    LocalDate week = LocalDate.of(2020, 5, 25);
    List<MlServicePort.FeatureEditCommand> edits =
        List.of(new MlServicePort.FeatureEditCommand("velocity_ratio", "set", 9999.0));

    // 5 calls (> cbWindowSize=2): each must throw InvalidSimulationException, never retry,
    // and never trip or count against the circuit breaker.
    for (int i = 0; i < 5; i++) {
      assertThrows(InvalidSimulationException.class, () -> adapter.whatIf(fid, week, edits));
    }
    wm.verify(5, postRequestedFor(urlEqualTo("/whatif")));
    assertEquals(CircuitBreaker.State.CLOSED, adapter.circuitBreaker().getState());
    assertEquals(0, adapter.circuitBreaker().getMetrics().getNumberOfFailedCalls());
  }

  @Test
  void circuitBreakerTransitionsClosedToOpenToHalfOpenToClosedWithInjectedClock() {
    wm.stubFor(post(urlEqualTo("/explain")).willReturn(aResponse().withStatus(503)));

    MutableClock clock = new MutableClock(1_700_000_000_000L);
    HttpMlServiceAdapter adapter = newAdapter(1000, 1, 2, 10_000L, 2, clock);
    assertEquals(CircuitBreaker.State.CLOSED, adapter.circuitBreaker().getState());

    // 2 consecutive failures trip CLOSED -> OPEN
    for (int i = 0; i < 2; i++) {
      assertThrows(
          MlServiceUnavailableException.class,
          () -> adapter.explain(new ProductFamilyId("0828047"), LocalDate.of(2020, 5, 25), 3));
    }
    assertEquals(CircuitBreaker.State.OPEN, adapter.circuitBreaker().getState());

    // While OPEN, HeatCheckApplicationService degrades gracefully to stale=true stored score
    ScoreStorePort store = mock(ScoreStorePort.class);
    LocalDate week = LocalDate.of(2020, 5, 25);
    ProductFamilyId fid = new ProductFamilyId("0828047");
    when(store.findActiveModelVersion()).thenReturn(Optional.of("lgbm-oof-sigmoid-v2"));
    when(store.findStoredReasons(fid, week, "lgbm-oof-sigmoid-v2")).thenReturn(List.of());
    when(store.findFamilyTimeline(fid))
        .thenReturn(
            List.of(new WeeklyRiskScore(fid, week, 0.72, 0.31, 1, true, "lgbm-oof-sigmoid-v2")));

    HeatCheckApplicationService appService =
        new HeatCheckApplicationService(store, adapter, () -> {}, clock);
    MlServicePort.ExplanationResult staleFallback = appService.getExplanation(fid, week);
    assertTrue(staleFallback.stale());
    assertEquals(0.72, staleFallback.rawScore(), 1e-9);
    // Verify WireMock was NOT called while circuit was OPEN
    wm.verify(2, postRequestedFor(urlEqualTo("/explain")));

    // Advance injected clock past waitDurationInOpenState (10_000ms) with ZERO Thread.sleep
    clock.advanceMillis(10_500L);
    wm.stubFor(
        post(urlEqualTo("/explain"))
            .willReturn(
                aResponse()
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(EXPLAIN_OK_JSON)));

    // First permitted call transitions OPEN -> HALF_OPEN
    MlServicePort.ExplanationResult halfOpen1 = adapter.explain(fid, week, 3);
    assertFalse(halfOpen1.stale());
    assertEquals(CircuitBreaker.State.HALF_OPEN, adapter.circuitBreaker().getState());

    // Second permitted call succeeds -> HALF_OPEN -> CLOSED
    MlServicePort.ExplanationResult halfOpen2 = adapter.explain(fid, week, 3);
    assertFalse(halfOpen2.stale());
    assertEquals(CircuitBreaker.State.CLOSED, adapter.circuitBreaker().getState());
  }
}
