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
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.WeeklyRiskScore;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import java.time.Clock;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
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
      int cbHalfOpenCalls) {
    return new HttpMlServiceAdapter(
        wm.baseUrl(),
        500,
        readTimeoutMs,
        retryMaxAttempts,
        20L,
        cbWindowSize,
        50.0f,
        cbWaitOpenMs,
        cbHalfOpenCalls,
        new ObjectMapper());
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

    HttpMlServiceAdapter adapter = newAdapter(1500, 3, 10, 1000, 2);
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
                    .withFixedDelay(400)
                    .withStatus(200)
                    .withHeader("Content-Type", "application/json")
                    .withBody(EXPLAIN_OK_JSON)));

    HttpMlServiceAdapter adapter = newAdapter(120, 2, 10, 1000, 2);
    assertThrows(
        MlServiceUnavailableException.class,
        () -> adapter.explain(new ProductFamilyId("0828047"), LocalDate.of(2020, 5, 25), 3));
    wm.verify(2, postRequestedFor(urlEqualTo("/explain")));
  }

  @Test
  void circuitBreakerTransitionsClosedToOpenToHalfOpenToClosedAndServesStaleFallback()
      throws Exception {
    wm.stubFor(post(urlEqualTo("/explain")).willReturn(aResponse().withStatus(503)));

    // No retries here so each explain() counts as 1 circuit-breaker call
    HttpMlServiceAdapter adapter = newAdapter(1000, 1, 2, 150L, 2);
    assertEquals(CircuitBreaker.State.CLOSED, adapter.circuitBreaker().getState());

    // 2 consecutive failures trip the circuit breaker from CLOSED -> OPEN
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
        new HeatCheckApplicationService(store, adapter, () -> {}, Clock.systemUTC());
    MlServicePort.ExplanationResult staleFallback = appService.getExplanation(fid, week);
    assertTrue(staleFallback.stale());
    assertEquals(0.72, staleFallback.rawScore(), 1e-9);
    // Verify WireMock was NOT called while circuit was OPEN
    wm.verify(2, postRequestedFor(urlEqualTo("/explain")));

    // Wait for waitDurationInOpenState (150ms) and restore healthy backend
    Thread.sleep(200L);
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
