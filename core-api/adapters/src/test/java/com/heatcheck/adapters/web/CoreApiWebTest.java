package com.heatcheck.adapters.web;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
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
import com.heatcheck.domain.NotFoundException;
import java.time.LocalDate;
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
}
