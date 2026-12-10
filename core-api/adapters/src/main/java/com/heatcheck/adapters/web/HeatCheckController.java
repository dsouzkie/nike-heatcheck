package com.heatcheck.adapters.web;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.RateLimiter;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.Flag;
import com.heatcheck.domain.FlagStatus;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.RateLimitExceededException;
import com.heatcheck.domain.Simulation;
import com.heatcheck.domain.WeeklyRiskScore;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import java.io.BufferedReader;
import java.io.StringReader;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.MediaType;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/v1")
public class HeatCheckController {

  private final HeatCheckApplicationService service;
  private final RateLimiter rateLimiter;
  private final ScoreStorePort store;
  private final ObjectMapper objectMapper;

  public HeatCheckController(
      HeatCheckApplicationService service,
      RateLimiter rateLimiter,
      ScoreStorePort store,
      ObjectMapper objectMapper) {
    this.service = service;
    this.rateLimiter = rateLimiter;
    this.store = store;
    this.objectMapper = objectMapper;
  }

  /**
   * Paginated watchlist. {@code minRisk} filters on {@code calibrated_prob}; ordered by {@code rank
   * ASC} (ADR-0017).
   */
  @GetMapping("/families")
  public HeatCheckApplicationService.WatchlistPage watchlist(
      @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate week,
      @RequestParam(defaultValue = "0.0") double minRisk,
      @RequestParam(defaultValue = "0") int page,
      @RequestParam(defaultValue = "50") int size) {
    int safeSize = Math.min(Math.max(size, 1), 200);
    return service.getWatchlist(week, minRisk, Math.max(page, 0), safeSize);
  }

  @GetMapping("/families/{id}")
  public HeatCheckApplicationService.FamilyDetail familyDetail(@PathVariable("id") String id) {
    return service.getFamilyDetail(new ProductFamilyId(id));
  }

  @GetMapping("/families/{id}/explanation")
  public MlServicePort.ExplanationResult explanation(
      @PathVariable("id") String id,
      @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate week) {
    return service.getExplanation(new ProductFamilyId(id), week);
  }

  @PostMapping("/simulations")
  public Simulation runSimulation(
      @RequestHeader("Idempotency-Key") String idempotencyKey,
      @Valid @RequestBody SimulationRequest req,
      Authentication auth) {
    String caller = auth != null ? auth.getName() : "anonymous";
    RateLimiter.RateLimitDecision decision = rateLimiter.tryConsume("sim:" + caller);
    if (!decision.allowed()) {
      throw new RateLimitExceededException(
          "Simulation rate limit exceeded for caller " + caller, decision.retryAfterSeconds());
    }
    List<MlServicePort.FeatureEditCommand> edits =
        req.edits().stream()
            .map(e -> new MlServicePort.FeatureEditCommand(e.feature(), e.mode(), e.value()))
            .toList();
    return service.runSimulation(
        idempotencyKey, new ProductFamilyId(req.familyId()), req.week(), edits);
  }

  @PatchMapping("/flags/{id}")
  public Flag updateFlag(
      @PathVariable("id") UUID id, @Valid @RequestBody UpdateFlagRequest req, Authentication auth) {
    String actor = auth != null ? auth.getName() : "system";
    return service.updateFlag(id, req.status(), req.note(), actor);
  }

  @GetMapping("/model/metrics")
  public Map<String, Object> modelMetrics() {
    return Map.of(
        "activeModelVersion", store.findActiveModelVersion().orElse("unknown"),
        "latestScoredWeek", store.findLatestScoredWeek().map(LocalDate::toString).orElse("none"),
        "driftStatus", "OK");
  }

  /**
   * ADMIN-only bulk import of weekly scores from {@code scores.ndjson} (ADR-0017; zero Parquet in
   * Java).
   */
  @PostMapping(
      value = "/admin/scoring-runs/import",
      consumes = {
        MediaType.TEXT_PLAIN_VALUE,
        "application/x-ndjson",
        MediaType.APPLICATION_JSON_VALUE
      })
  public ImportResponse importWeeklyScores(
      @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
          LocalDate dataCutoff,
      @RequestBody String ndjsonBody) {
    List<WeeklyRiskScore> scores = new ArrayList<>();
    String modelVersion = null;
    try (BufferedReader reader = new BufferedReader(new StringReader(ndjsonBody))) {
      String line;
      while ((line = reader.readLine()) != null) {
        String trimmed = line.trim();
        if (trimmed.isEmpty()) {
          continue;
        }
        JsonNode node = objectMapper.readTree(trimmed);
        String mv = node.get("model_version").asText();
        modelVersion = mv;
        scores.add(
            new WeeklyRiskScore(
                new ProductFamilyId(node.get("family_id").asText()),
                LocalDate.parse(node.get("week_start").asText()),
                node.get("raw_score").asDouble(),
                node.get("calibrated_prob").asDouble(),
                node.get("rank").asInt(),
                node.get("is_flagged").asBoolean(),
                mv));
      }
    } catch (Exception ex) {
      throw new IllegalArgumentException("Invalid scores.ndjson payload: " + ex.getMessage(), ex);
    }
    if (scores.isEmpty() || modelVersion == null) {
      throw new IllegalArgumentException("scores.ndjson payload contained no score rows");
    }
    int imported = service.importWeeklyScores(modelVersion, dataCutoff, scores);
    return new ImportResponse(modelVersion, imported);
  }

  @PostMapping("/admin/scoring-runs/{week}/complete")
  public Map<String, Object> completeScoringRun(@PathVariable("week") String week) {
    service.completeScoringRun();
    return Map.of("week", week, "cacheInvalidated", true);
  }

  public record FeatureEditDto(@NotBlank String feature, @NotBlank String mode, double value) {}

  public record SimulationRequest(
      @NotBlank String familyId,
      @NotNull LocalDate week,
      @NotEmpty List<@Valid FeatureEditDto> edits) {}

  public record UpdateFlagRequest(@NotNull FlagStatus status, String note) {}

  public record ImportResponse(String modelVersion, int importedRows) {}
}
