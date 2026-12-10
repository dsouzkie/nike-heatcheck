package com.heatcheck.adapters.web;

import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.heatcheck.adapters.config.SecurityConfig;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.IdempotencyConflictException;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.NotFoundException;
import com.heatcheck.domain.ProductFamilyId;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.util.Base64;
import java.util.List;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(controllers = HeatCheckController.class)
@Import({SecurityConfig.class, GlobalExceptionHandler.class})
class CoreApiWebTest {

  @Autowired private MockMvc mvc;
  @MockitoBean private HeatCheckApplicationService service;
  @MockitoBean private RateLimiter rateLimiter;
  @MockitoBean private ScoreStorePort store;

  @Test
  void enforcesJwtRbacForAdminImportAndPlannerWatchlist() throws Exception {
    String ndjson =
        "{\"family_id\":\"0828047\",\"week_start\":\"2020-05-25\",\"raw_score\":0.72,"
            + "\"calibrated_prob\":0.31,\"rank\":1,\"is_flagged\":true,"
            + "\"model_version\":\"lgbm-oof-sigmoid-v2\"}\n";

    // Unauthenticated -> 401
    mvc.perform(get("/v1/families")).andExpect(status().isUnauthorized());

    // PLANNER calling ADMIN import -> 403
    mvc.perform(
            post("/v1/admin/scoring-runs/import")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .contentType("application/x-ndjson")
                .content(ndjson))
        .andExpect(status().isForbidden());

    // ADMIN calling import -> 200
    when(service.importWeeklyScores(eq("lgbm-oof-sigmoid-v2"), any(), anyList())).thenReturn(1);
    mvc.perform(
            post("/v1/admin/scoring-runs/import")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                .contentType("application/x-ndjson")
                .content(ndjson))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.importedRows").value(1));
  }

  @Test
  void returnsRfc9457ProblemJsonOnNotFoundConflictAndRateLimit() throws Exception {
    when(service.getFamilyDetail(any())).thenThrow(new NotFoundException("Family missing"));
    mvc.perform(
            get("/v1/families/9999999")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER"))))
        .andExpect(status().isNotFound())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.title").value("Resource Not Found"));

    // Idempotency-Key conflict -> 409 problem+json
    when(rateLimiter.tryConsume(any())).thenReturn(new RateLimiter.RateLimitDecision(true, 10, 0L));
    when(service.runSimulation(eq("dup-key"), any(), eq(LocalDate.of(2020, 5, 25)), anyList()))
        .thenThrow(new IdempotencyConflictException("Payload mismatch"));

    String simBody =
        "{\"familyId\":\"0828047\",\"week\":\"2020-05-25\","
            + "\"edits\":[{\"feature\":\"active_variants\",\"mode\":\"multiply\",\"value\":0.8}]}";
    mvc.perform(
            post("/v1/simulations")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .header("Idempotency-Key", "dup-key")
                .contentType(MediaType.APPLICATION_JSON)
                .content(simBody))
        .andExpect(status().isConflict())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.title").value("Idempotency Conflict"));

    // Rate limit exceeded -> 429 + Retry-After + problem+json
    when(rateLimiter.tryConsume(any()))
        .thenReturn(new RateLimiter.RateLimitDecision(false, 0, 15L));
    mvc.perform(
            post("/v1/simulations")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .header("Idempotency-Key", "key-2")
                .contentType(MediaType.APPLICATION_JSON)
                .content(simBody))
        .andExpect(status().isTooManyRequests())
        .andExpect(header().string("Retry-After", "15"))
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON));
  }

  @Test
  void importRejectsMalformedLineAtomicallyAndEnforcesSizeLimit() throws Exception {
    String validLine =
        "{\"family_id\":\"0828047\",\"week_start\":\"2020-05-25\",\"raw_score\":0.72,"
            + "\"calibrated_prob\":0.31,\"rank\":1,\"is_flagged\":true,"
            + "\"model_version\":\"lgbm-oof-sigmoid-v2\"}\n";
    String withMalformed = validLine + "{not-valid-json}\n";

    // Malformed line -> 400 problem+json and 0 rows imported (atomic fail-fast)
    mvc.perform(
            post("/v1/admin/scoring-runs/import")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                .contentType("application/x-ndjson")
                .content(withMalformed))
        .andExpect(status().isBadRequest())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON));
    verify(service, never()).importWeeklyScores(any(), any(), anyList());

    // Payload exceeding 5 MB -> 413 problem+json
    String huge = "x".repeat(HeatCheckController.MAX_IMPORT_BYTES + 10);
    mvc.perform(
            post("/v1/admin/scoring-runs/import")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                .contentType("application/x-ndjson")
                .content(huge))
        .andExpect(status().isPayloadTooLarge())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON));
  }

  @Test
  void jwtRejectsExpiredAndAlgNoneTokensAndFailsProdDefaultSecret() throws Exception {
    // Non-dev profile with default secret must fail startup
    assertThrows(
        IllegalStateException.class,
        () ->
            SecurityConfig.validateJwtSecret(
                SecurityConfig.DEV_DEFAULT_JWT_SECRET, new String[] {"prod"}));

    // alg=none unsigned token -> 401
    String noneHeader = base64Url("{\"alg\":\"none\",\"typ\":\"JWT\"}");
    String payload =
        base64Url(
            "{\"sub\":\"mallory\",\"role\":\"ADMIN\",\"exp\":"
                + (Instant.now().getEpochSecond() + 3600)
                + "}");
    String algNoneToken = noneHeader + "." + payload + ".";
    mvc.perform(get("/v1/families").header("Authorization", "Bearer " + algNoneToken))
        .andExpect(status().isUnauthorized());

    // Expired HS256 token -> 401
    String expiredToken =
        signHs256(
            "{\"sub\":\"alice\",\"role\":\"PLANNER\",\"exp\":"
                + (Instant.now().getEpochSecond() - 60)
                + "}",
            SecurityConfig.DEV_DEFAULT_JWT_SECRET);
    mvc.perform(get("/v1/families").header("Authorization", "Bearer " + expiredToken))
        .andExpect(status().isUnauthorized());
  }

  @Test
  void reconciliationEndpointIsAdminOnlyAndReturnsMissingFlagFamilies() throws Exception {
    LocalDate week = LocalDate.of(2020, 5, 25);
    when(store.findUnreconciledFlags(week))
        .thenReturn(
            List.of(
                new ScoreStorePort.UnreconciledFlag(
                    new ProductFamilyId("0828047"), week, "lgbm-oof-sigmoid-v2", 1)));

    // PLANNER -> 403
    mvc.perform(
            get("/v1/admin/scoring-runs/2020-05-25/reconciliation")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER"))))
        .andExpect(status().isForbidden());

    // ADMIN -> 200 with missing family list
    mvc.perform(
            get("/v1/admin/scoring-runs/2020-05-25/reconciliation")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN"))))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.missingFlagCount").value(1))
        .andExpect(jsonPath("$.missingFamilyIds[0]").value("0828047"));
  }

  @Test
  void simulationOutageReturns503ProblemJson() throws Exception {
    when(rateLimiter.tryConsume(any())).thenReturn(new RateLimiter.RateLimitDecision(true, 10, 0));
    when(service.runSimulation(eq("sim-outage-1"), any(), any(), anyList()))
        .thenThrow(new MlServiceUnavailableException("ml-service circuit breaker is OPEN"));

    String body =
        "{\"familyId\":\"0828047\",\"week\":\"2020-05-25\","
            + "\"edits\":[{\"feature\":\"active_variants\",\"mode\":\"multiply\",\"value\":0.8}]}";
    mvc.perform(
            post("/v1/simulations")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .header("Idempotency-Key", "sim-outage-1")
                .contentType(MediaType.APPLICATION_JSON)
                .content(body))
        .andExpect(status().isServiceUnavailable())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.status").value(503));
  }

  @Test
  void simulationOutOfBoundsReturns422ProblemJsonNot503() throws Exception {
    when(rateLimiter.tryConsume(any())).thenReturn(new RateLimiter.RateLimitDecision(true, 10, 0));
    when(service.runSimulation(eq("sim-oob-1"), any(), any(), anyList()))
        .thenThrow(new InvalidSimulationException("Edited value 9999.0 outside [p1, p99] bounds"));

    String body =
        "{\"familyId\":\"0828047\",\"week\":\"2020-05-25\","
            + "\"edits\":[{\"feature\":\"velocity_ratio\",\"mode\":\"set\",\"value\":9999.0}]}";
    mvc.perform(
            post("/v1/simulations")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .header("Idempotency-Key", "sim-oob-1")
                .contentType(MediaType.APPLICATION_JSON)
                .content(body))
        .andExpect(status().isUnprocessableEntity())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.status").value(422));
  }

  @Test
  void flagDispositionRejectsNoteExceeding500CharsWith400ProblemJson() throws Exception {
    String longNote = "a".repeat(5000);
    String body = "{\"status\":\"ACKNOWLEDGED\",\"note\":\"" + longNote + "\"}";
    mvc.perform(
            patch("/v1/flags/00000000-0000-0000-0000-000000000001")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER")))
                .contentType(MediaType.APPLICATION_JSON)
                .content(body))
        .andExpect(status().isBadRequest())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON));
  }

  @Test
  void modelMetricsReturnsBaselineReportAndWhatIfBoundsWithModelVersion() throws Exception {
    when(store.findActiveModelVersion()).thenReturn(java.util.Optional.of("lgbm-oof-sigmoid-v2"));
    when(store.findLatestScoredWeek()).thenReturn(java.util.Optional.of(LocalDate.of(2020, 5, 25)));

    mvc.perform(
            get("/v1/model/metrics")
                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_PLANNER"))))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.activeModelVersion").value("lgbm-oof-sigmoid-v2"))
        .andExpect(jsonPath("$.driftStatus").value("TBD (measure in Phase 7)"))
        .andExpect(jsonPath("$.holdoutSpent").value(true))
        .andExpect(jsonPath("$.baselineReport").isMap())
        .andExpect(jsonPath("$.modelHealthSummary.holdout_v1_verbatim.length()").value(5))
        .andExpect(jsonPath("$.modelHealthSummary.per_fold_lift.length()").value(5))
        .andExpect(jsonPath("$.whatIfBounds.modelVersion").value("lgbm-oof-sigmoid-v2"))
        .andExpect(jsonPath("$.whatIfBounds.boundsP1P99.active_variants").isArray());
  }

  private static String base64Url(String text) {
    return Base64.getUrlEncoder()
        .withoutPadding()
        .encodeToString(text.getBytes(StandardCharsets.UTF_8));
  }

  private static String signHs256(String payloadJson, String secret) throws Exception {
    String header = base64Url("{\"alg\":\"HS256\",\"typ\":\"JWT\"}");
    String body = base64Url(payloadJson);
    String signingInput = header + "." + body;
    Mac mac = Mac.getInstance("HmacSHA256");
    mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
    String sig =
        Base64.getUrlEncoder()
            .withoutPadding()
            .encodeToString(mac.doFinal(signingInput.getBytes(StandardCharsets.UTF_8)));
    return signingInput + "." + sig;
  }
}
