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
import jakarta.validation.constraints.Size;
import java.io.BufferedReader;
import java.io.StringReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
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

  /** Maximum NDJSON import body size (5 MB). */
  public static final int MAX_IMPORT_BYTES = 5 * 1024 * 1024;

  /** Maximum number of score rows accepted in a single import request. */
  public static final int MAX_IMPORT_ROWS = 25_000;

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
  public ModelMetricsResponse modelMetrics() {
    String activeMv = store.findActiveModelVersion().orElse("lgbm-oof-sigmoid-v2");
    String latestWeek = store.findLatestScoredWeek().map(LocalDate::toString).orElse("2020-05-25");
    JsonNode baseline = readJsonArtifact("metrics/baseline.json");
    JsonNode healthSummary = readJsonArtifact("metrics/model_health_summary.json");
    JsonNode boundsNode = readJsonArtifact("metrics/whatif_bounds.json");
    WhatIfBoundsDto whatIfBounds = null;
    if (boundsNode != null && boundsNode.has("model_version") && boundsNode.has("bounds_p1_p99")) {
      Map<String, List<Double>> boundsMap = new java.util.LinkedHashMap<>();
      boundsNode
          .get("bounds_p1_p99")
          .fields()
          .forEachRemaining(
              e -> {
                if (e.getValue().isArray() && e.getValue().size() == 2) {
                  boundsMap.put(
                      e.getKey(),
                      List.of(e.getValue().get(0).asDouble(), e.getValue().get(1).asDouble()));
                }
              });
      whatIfBounds =
          new WhatIfBoundsDto(
              boundsNode.get("model_version").asText(),
              boundsNode.has("train_end") ? boundsNode.get("train_end").asText() : "2020-04-20",
              boundsMap);
    }
    JsonNode driftNode = readJsonArtifact("metrics/drift_latest.json");
    String driftStatus =
        (driftNode != null && driftNode.has("status"))
            ? driftNode.get("status").asText()
            : "INSUFFICIENT_SAMPLES";
    return new ModelMetricsResponse(
        activeMv,
        latestWeek,
        driftStatus,
        "2020-04-20",
        true,
        baseline,
        healthSummary,
        whatIfBounds);
  }

  private JsonNode readJsonArtifact(String relativePath) {
    List<Path> candidates =
        List.of(
            Path.of(relativePath), Path.of("..", relativePath), Path.of("..", "..", relativePath));
    for (Path p : candidates) {
      if (Files.isRegularFile(p)) {
        try {
          return objectMapper.readTree(p.toFile());
        } catch (Exception ignored) {
          // continue
        }
      }
    }
    return null;
  }

  /**
   * ADMIN-only bulk import of weekly scores from {@code scores.ndjson} (ADR-0017; zero Parquet in
   * Java).
   *
   * <p>Malformed-line policy (atomic fail-fast): every non-blank line is parsed and validated
   * before any database write occurs. A single malformed line rejects the entire batch with HTTP
   * 400 {@code problem+json} and writes zero rows. Payloads exceeding {@link #MAX_IMPORT_BYTES} or
   * {@link #MAX_IMPORT_ROWS} are rejected with HTTP 413 {@code problem+json}.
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
    if (ndjsonBody != null
        && ndjsonBody.getBytes(StandardCharsets.UTF_8).length > MAX_IMPORT_BYTES) {
      throw new PayloadTooLargeException(
          "scores.ndjson exceeds maximum allowed size of " + MAX_IMPORT_BYTES + " bytes");
    }
    List<WeeklyRiskScore> scores = new ArrayList<>();
    String modelVersion = null;
    int lineNumber = 0;
    try (BufferedReader reader = new BufferedReader(new StringReader(ndjsonBody))) {
      String line;
      while ((line = reader.readLine()) != null) {
        lineNumber++;
        String trimmed = line.trim();
        if (trimmed.isEmpty()) {
          continue;
        }
        if (scores.size() >= MAX_IMPORT_ROWS) {
          throw new PayloadTooLargeException(
              "scores.ndjson exceeds maximum allowed row count of " + MAX_IMPORT_ROWS);
        }
        JsonNode node = objectMapper.readTree(trimmed);
        String mv = requireText(node, "model_version", lineNumber);
        modelVersion = mv;
        scores.add(
            new WeeklyRiskScore(
                new ProductFamilyId(requireText(node, "family_id", lineNumber)),
                LocalDate.parse(requireText(node, "week_start", lineNumber)),
                requireNumber(node, "raw_score", lineNumber).asDouble(),
                requireNumber(node, "calibrated_prob", lineNumber).asDouble(),
                requireNumber(node, "rank", lineNumber).asInt(),
                requireBoolean(node, "is_flagged", lineNumber),
                mv));
      }
    } catch (PayloadTooLargeException ex) {
      throw ex;
    } catch (Exception ex) {
      throw new IllegalArgumentException(
          "Invalid scores.ndjson at line " + lineNumber + ": " + ex.getMessage(), ex);
    }
    if (scores.isEmpty() || modelVersion == null) {
      throw new IllegalArgumentException("scores.ndjson payload contained no score rows");
    }
    int imported = service.importWeeklyScores(modelVersion, dataCutoff, scores);
    return new ImportResponse(modelVersion, imported);
  }

  private static String requireText(JsonNode node, String field, int lineNumber) {
    JsonNode child = node.get(field);
    if (child == null || !child.isTextual() || child.asText().isBlank()) {
      throw new IllegalArgumentException(
          "Missing or invalid string field '" + field + "' on line " + lineNumber);
    }
    return child.asText();
  }

  private static JsonNode requireNumber(JsonNode node, String field, int lineNumber) {
    JsonNode child = node.get(field);
    if (child == null || !child.isNumber()) {
      throw new IllegalArgumentException(
          "Missing or invalid numeric field '" + field + "' on line " + lineNumber);
    }
    return child;
  }

  private static boolean requireBoolean(JsonNode node, String field, int lineNumber) {
    JsonNode child = node.get(field);
    if (child == null || !child.isBoolean()) {
      throw new IllegalArgumentException(
          "Missing or invalid boolean field '" + field + "' on line " + lineNumber);
    }
    return child.asBoolean();
  }

  @PostMapping("/admin/scoring-runs/{week}/complete")
  public Map<String, Object> completeScoringRun(@PathVariable("week") String week) {
    service.completeScoringRun();
    return Map.of("week", week, "cacheInvalidated", true);
  }

  /**
   * ADMIN-only reconciliation endpoint (ADR-0017): returns flagged weekly_scores rows missing a
   * corresponding {@code flags} workflow row.
   */
  @GetMapping("/admin/scoring-runs/{week}/reconciliation")
  public ReconciliationResponse reconciliation(
      @PathVariable("week") @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate week) {
    List<ScoreStorePort.UnreconciledFlag> missing = store.findUnreconciledFlags(week);
    return new ReconciliationResponse(
        week, missing.size(), missing.stream().map(u -> u.familyId().value()).toList());
  }

  public record FeatureEditDto(@NotBlank String feature, @NotBlank String mode, double value) {}

  public record SimulationRequest(
      @NotBlank String familyId,
      @NotNull LocalDate week,
      @NotEmpty List<@Valid FeatureEditDto> edits) {}

  public record UpdateFlagRequest(@NotNull FlagStatus status, @Size(max = 500) String note) {}

  public record WhatIfBoundsDto(
      String modelVersion, String trainEnd, Map<String, List<Double>> boundsP1P99) {}

  public record ModelMetricsResponse(
      String activeModelVersion,
      String latestScoredWeek,
      String driftStatus,
      String trainEndDate,
      boolean holdoutSpent,
      JsonNode baselineReport,
      JsonNode modelHealthSummary,
      WhatIfBoundsDto whatIfBounds) {}

  public record ImportResponse(String modelVersion, int importedRows) {}

  public record ReconciliationResponse(
      LocalDate week, int missingFlagCount, List<String> missingFamilyIds) {}
}
