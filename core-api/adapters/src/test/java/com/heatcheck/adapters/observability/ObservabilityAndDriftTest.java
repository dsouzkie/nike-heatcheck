package com.heatcheck.adapters.observability;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.matching;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.postRequestedFor;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.tomakehurst.wiremock.WireMockServer;
import com.github.tomakehurst.wiremock.core.WireMockConfiguration;
import com.heatcheck.adapters.client.HttpMlServiceAdapter;
import com.heatcheck.domain.ProductFamilyId;
import io.micrometer.core.instrument.Meter;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import jakarta.servlet.FilterChain;
import java.time.Clock;
import java.time.LocalDate;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

/**
 * Verifies Phase 7a observability invariants (ADR-0027, ADR-0028):
 *
 * <ul>
 *   <li>One W3C {@code trace_id} propagates from incoming {@code web} {@code traceparent} header
 *       into {@code core-api} MDC logs and outgoing {@code ml-service} HTTP requests.
 *   <li>Drift metrics exported by {@link DriftMetricsExporter} never attach {@code family_id} as a
 *       Prometheus label.
 * </ul>
 */
class ObservabilityAndDriftTest {

  @Test
  void propagatesSingleTraceIdFromIncomingTraceparentToCoreApiMdcAndMlServiceRequest()
      throws Exception {
    WireMockServer wireMock = new WireMockServer(WireMockConfiguration.options().dynamicPort());
    wireMock.start();
    try {
      wireMock.stubFor(
          post(urlEqualTo("/explain"))
              .willReturn(
                  aResponse()
                      .withStatus(200)
                      .withHeader("Content-Type", "application/json")
                      .withBody(
                          "{\"raw_score\":0.59,\"calibrated_prob\":0.55,"
                              + "\"model_version\":\"lgbm-oof-sigmoid-v2\",\"reasons\":[]}")));

      HttpMlServiceAdapter mlClient =
          new HttpMlServiceAdapter(
              wireMock.baseUrl(),
              2000,
              2000,
              1,
              50,
              6,
              50.0f,
              10_000,
              2,
              new ObjectMapper(),
              Clock.systemUTC());

      String expectedTraceId = "aabbccddeeff00112233445566778899";
      String incomingTraceparent = "00-" + expectedTraceId + "-1122334455667788-01";

      TraceContextFilter filter = new TraceContextFilter();
      MockHttpServletRequest req = new MockHttpServletRequest("GET", "/v1/families/0828047");
      req.addHeader(TraceContextFilter.TRACEPARENT_HEADER, incomingTraceparent);
      MockHttpServletResponse res = new MockHttpServletResponse();

      final String[] capturedMdcTraceId = new String[1];
      FilterChain chain =
          (sReq, sRes) -> {
            capturedMdcTraceId[0] = MDC.get(TraceContextFilter.MDC_TRACE_ID);
            mlClient.explain(new ProductFamilyId("0828047"), LocalDate.of(2020, 5, 25), 3);
          };

      filter.doFilter(req, res, chain);

      assertEquals(expectedTraceId, capturedMdcTraceId[0]);
      assertEquals(expectedTraceId, res.getHeader(TraceContextFilter.TRACE_ID_HEADER));
      wireMock.verify(
          postRequestedFor(urlEqualTo("/explain"))
              .withHeader(
                  TraceContextFilter.TRACEPARENT_HEADER,
                  matching("^00-" + expectedTraceId + "-[0-9a-f]{16}-01$")));
    } finally {
      wireMock.stop();
    }
  }

  @Test
  void driftExporterRegistersBoundedFeatureGaugesWithZeroFamilyIdLabels() throws Exception {
    SimpleMeterRegistry registry = new SimpleMeterRegistry();
    ObjectMapper mapper = new ObjectMapper();
    DriftMetricsExporter exporter = new DriftMetricsExporter(mapper, registry);

    String sampleJson =
        """
        {
          "status": "CRITICAL",
          "max_psi": 0.42,
          "score_drift": {"psi": 0.31, "ks": 0.22},
          "features": {
            "units_w": {"psi": 0.42, "ks": 0.25},
            "velocity_ratio": {"psi": 0.08, "ks": 0.06}
          }
        }
        """;
    exporter.applyDriftJson(mapper.readTree(sampleJson));

    assertEquals("CRITICAL", exporter.latestStatus());
    assertEquals(0.42, exporter.latestMaxPsi(), 1e-6);
    assertNotNull(registry.find("heatcheck.drift.max.psi").gauge());
    assertEquals(2.0, registry.find("heatcheck.drift.status.code").gauge().value(), 1e-6);
    assertEquals(
        0.42,
        registry.find("heatcheck.drift.feature.psi").tag("feature", "units_w").gauge().value(),
        1e-6);

    for (Meter meter : registry.getMeters()) {
      boolean hasFamilyIdTag =
          meter.getId().getTags().stream().anyMatch(t -> "family_id".equals(t.getKey()));
      assertFalse(hasFamilyIdTag, "Prometheus meters must never carry family_id label");
    }
    assertTrue(
        registry.find("heatcheck.drift.feature.ks").tag("feature", "velocity_ratio").gauge()
            != null);
  }
}
