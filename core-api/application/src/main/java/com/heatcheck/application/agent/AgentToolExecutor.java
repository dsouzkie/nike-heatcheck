package com.heatcheck.application.agent;

import com.heatcheck.application.port.LlmClient;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.NotFoundException;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.WeeklyRiskScore;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Executes the 5 read-only agent tools directly against {@link HeatCheckApplicationService} and
 * {@link ScoreStorePort} (ADR-0022).
 *
 * <p>Tool outputs contain zero timestamps, traceIds, or latencies so replay hashes remain 100%
 * deterministic.
 */
public class AgentToolExecutor {

  public static final int FIXED_HORIZON_WEEKS = 4;

  private static final Set<String> FRACTION_FEATURES =
      Set.of(
          "share_of_lifetime_sales_so_far",
          "new_buyer_ratio",
          "repeat_buyer_ratio",
          "new_buyer_ratio_change_4w",
          "variant_growth_4w",
          "peer_markdown_rate",
          "online_share",
          "online_share_change_4w");

  private final HeatCheckApplicationService appService;
  private final ScoreStorePort store;
  private final MlServicePort mlService;

  public AgentToolExecutor(
      HeatCheckApplicationService appService, ScoreStorePort store, MlServicePort mlService) {
    this.appService = appService;
    this.store = store;
    this.mlService = mlService;
  }

  public List<LlmClient.ToolDefinition> toolDefinitions() {
    return List.of(
        new LlmClient.ToolDefinition(
            "list_flagged_families",
            "List top product families ranked by 4-week markdown risk. minRisk filters on calibrated_prob.",
            Map.of(
                "type",
                "object",
                "properties",
                Map.of(
                    "minRisk",
                    Map.of("type", "number", "description", "Minimum calibrated_prob in [0, 1]"),
                    "limit",
                    Map.of("type", "integer", "description", "Max families to return (1-50)"),
                    "week",
                    Map.of(
                        "type",
                        "string",
                        "description",
                        "Optional ISO week_start YYYY-MM-DD (defaults to latest scored week)")))),
        new LlmClient.ToolDefinition(
            "explain_flag",
            "Explain why a product family is flagged for a week using SHAP log-odds reasons.",
            Map.of(
                "type",
                "object",
                "required",
                List.of("familyId"),
                "properties",
                Map.of(
                    "familyId",
                    Map.of("type", "string", "description", "7-digit product family ID"),
                    "week",
                    Map.of(
                        "type", "string", "description", "Optional ISO week_start YYYY-MM-DD")))),
        new LlmClient.ToolDefinition(
            "run_whatif",
            "Run model sensitivity counterfactual by editing feature values within [p1, p99] bounds.",
            Map.of(
                "type",
                "object",
                "required",
                List.of("familyId", "edits"),
                "properties",
                Map.of(
                    "familyId",
                    Map.of("type", "string"),
                    "week",
                    Map.of("type", "string"),
                    "edits",
                    Map.of(
                        "type",
                        "array",
                        "items",
                        Map.of(
                            "type",
                            "object",
                            "required",
                            List.of("feature", "mode", "value"),
                            "properties",
                            Map.of(
                                "feature",
                                Map.of("type", "string"),
                                "mode",
                                Map.of("type", "string", "enum", List.of("multiply", "set")),
                                "value",
                                Map.of("type", "number"))))))),
        new LlmClient.ToolDefinition(
            "compare_families",
            "Compare 2 to 5 product families side-by-side for a week (defaults to latest).",
            Map.of(
                "type",
                "object",
                "required",
                List.of("ids"),
                "properties",
                Map.of(
                    "ids",
                    Map.of("type", "array", "items", Map.of("type", "string")),
                    "week",
                    Map.of("type", "string")))),
        new LlmClient.ToolDefinition(
            "get_model_metrics",
            "Return active model version, latest scored week, drift status, and 4-week horizon.",
            Map.of("type", "object", "properties", Map.of())));
  }

  public ToolExecutionResult execute(
      LlmClient.ToolCall call, NumericGroundingVerifier.GroundingContext.Builder grounding) {
    Map<String, Object> args = call.arguments() != null ? call.arguments() : Map.of();
    try {
      return switch (call.name()) {
        case "list_flagged_families" -> execListFlagged(args, grounding);
        case "explain_flag" -> execExplainFlag(args, grounding);
        case "run_whatif" -> execRunWhatIf(args, grounding);
        case "compare_families" -> execCompareFamilies(args, grounding);
        case "get_model_metrics" -> execGetModelMetrics(grounding);
        default ->
            new ToolExecutionResult(
                false,
                "Rejected unknown tool: " + call.name(),
                SimpleJson.canonical(
                    Map.of(
                        "error_code",
                        "UNKNOWN_TOOL",
                        "message",
                        "Tool '"
                            + PromptSanitizer.sanitizeText(call.name())
                            + "' is not allowed.")),
                false,
                false,
                null,
                true);
      };
    } catch (InvalidSimulationException ex) {
      return new ToolExecutionResult(
          false,
          "Out-of-bounds what-if edit (422)",
          SimpleJson.canonical(
              Map.of(
                  "error_code",
                  "OUT_OF_BOUNDS_422",
                  "message",
                  PromptSanitizer.sanitizeText(ex.getMessage()))),
          false,
          true,
          null,
          false);
    } catch (MlServiceUnavailableException ex) {
      return new ToolExecutionResult(
          false,
          "ml-service unavailable",
          SimpleJson.canonical(
              Map.of(
                  "error_code",
                  "ML_SERVICE_UNAVAILABLE",
                  "message",
                  PromptSanitizer.sanitizeText(ex.getMessage()))),
          false,
          false,
          null,
          false);
    } catch (NotFoundException | IllegalArgumentException ex) {
      return new ToolExecutionResult(
          false,
          ex.getMessage(),
          SimpleJson.canonical(
              Map.of(
                  "error_code",
                  "NOT_FOUND_OR_INVALID",
                  "message",
                  PromptSanitizer.sanitizeText(ex.getMessage()))),
          false,
          false,
          null,
          false);
    }
  }

  private ToolExecutionResult execListFlagged(
      Map<String, Object> args, NumericGroundingVerifier.GroundingContext.Builder grounding) {
    double minRisk = asDouble(args.get("minRisk"), 0.0);
    int limit = Math.min(Math.max(asInt(args.get("limit"), 10), 1), 50);
    LocalDate week = parseOptionalWeek(args.get("week"));

    HeatCheckApplicationService.WatchlistPage page =
        appService.getWatchlist(week, minRisk, 0, limit);
    grounding.addIgnoredToken(page.modelVersion());
    grounding.addBare(page.totalElements());
    grounding.addListLength(page.items().size());

    List<Map<String, Object>> items = new ArrayList<>();
    for (ScoreStorePort.WatchlistRow row : page.items()) {
      grounding.addFamilyId(row.familyId().value());
      grounding.addBare(row.rank());
      grounding.addBare(row.rawScore());
      grounding.addFraction(row.calibratedProb());

      Map<String, Object> m = new LinkedHashMap<>();
      m.put("family_id", row.familyId().value());
      m.put("name", PromptSanitizer.sanitizeText(row.familyName()));
      m.put("product_type", PromptSanitizer.sanitizeText(row.productType()));
      m.put("week_start", row.weekStart().toString());
      m.put("rank", row.rank());
      m.put("raw_score_log_odds", row.rawScore());
      m.put("calibrated_prob", row.calibratedProb());
      m.put("is_flagged", row.isFlagged());
      m.put("flag_status", row.flagStatus() != null ? row.flagStatus() : "NONE");
      items.add(m);
    }

    Map<String, Object> payload = new LinkedHashMap<>();
    payload.put("horizon_weeks", FIXED_HORIZON_WEEKS);
    payload.put("week_start", page.weekStart().toString());
    payload.put("model_version", page.modelVersion());
    payload.put("total_matching", page.totalElements());
    payload.put("items", items);

    return new ToolExecutionResult(
        true,
        "Returned " + items.size() + " families for week " + page.weekStart(),
        SimpleJson.canonical(payload),
        false,
        false,
        page.modelVersion(),
        false);
  }

  private ToolExecutionResult execExplainFlag(
      Map<String, Object> args, NumericGroundingVerifier.GroundingContext.Builder grounding) {
    String famStr = asString(args.get("familyId"));
    if (famStr == null || famStr.isBlank()) {
      throw new IllegalArgumentException("familyId is required");
    }
    ProductFamilyId fid = new ProductFamilyId(famStr);
    LocalDate week = resolveWeekOrLatest(args.get("week"));

    MlServicePort.ExplanationResult exp = appService.getExplanation(fid, week);
    grounding.addFamilyId(fid.value());
    grounding.addIgnoredToken(exp.modelVersion());
    grounding.addBare(exp.rawScore());
    grounding.addFraction(exp.calibratedProb());
    grounding.addListLength(exp.reasons().size());

    List<Map<String, Object>> reasons = new ArrayList<>();
    for (Reason r : exp.reasons()) {
      grounding.addBare(r.contribution());
      if (r.value() != null) {
        if (FRACTION_FEATURES.contains(r.feature())) {
          grounding.addFraction(r.value());
        } else {
          grounding.addBare(r.value());
        }
      }
      Map<String, Object> rm = new LinkedHashMap<>();
      rm.put("feature", r.feature());
      rm.put("value", r.value());
      rm.put("contribution_log_odds", r.contribution());
      rm.put("unit", r.unit());
      rm.put("direction", r.direction());
      rm.put("text", PromptSanitizer.sanitizeText(r.text()));
      reasons.add(rm);
    }

    Map<String, Object> payload = new LinkedHashMap<>();
    payload.put("family_id", fid.value());
    payload.put("week_start", week.toString());
    payload.put("horizon_weeks", FIXED_HORIZON_WEEKS);
    payload.put("model_version", exp.modelVersion());
    payload.put("raw_score_log_odds", exp.rawScore());
    payload.put("calibrated_prob", exp.calibratedProb());
    payload.put("stale", exp.stale());
    payload.put("reasons", reasons);

    return new ToolExecutionResult(
        true,
        "Explained family " + fid.value() + " for " + week + (exp.stale() ? " (stale)" : ""),
        SimpleJson.canonical(payload),
        exp.stale(),
        false,
        exp.modelVersion(),
        false);
  }

  @SuppressWarnings("unchecked")
  private ToolExecutionResult execRunWhatIf(
      Map<String, Object> args, NumericGroundingVerifier.GroundingContext.Builder grounding) {
    String famStr = asString(args.get("familyId"));
    if (famStr == null || famStr.isBlank()) {
      throw new IllegalArgumentException("familyId is required");
    }
    ProductFamilyId fid = new ProductFamilyId(famStr);
    LocalDate week = resolveWeekOrLatest(args.get("week"));

    Object rawEdits = args.get("edits");
    if (!(rawEdits instanceof List<?> editList) || editList.isEmpty()) {
      throw new IllegalArgumentException("edits array must be non-empty");
    }
    List<MlServicePort.FeatureEditCommand> commands = new ArrayList<>();
    for (Object item : editList) {
      if (item instanceof Map<?, ?> em) {
        String feature = asString(em.get("feature"));
        String mode = asString(em.get("mode"));
        double value = asDouble(em.get("value"), Double.NaN);
        if (feature == null || mode == null || Double.isNaN(value)) {
          throw new IllegalArgumentException("Each edit requires feature, mode, and numeric value");
        }
        commands.add(new MlServicePort.FeatureEditCommand(feature, mode, value));
        grounding.addBare(value);
        if ("multiply".equalsIgnoreCase(mode)) {
          // Ground only percentages derived from an executed run_whatif edit (e.g. 0.8 -> 20% cut /
          // 80%)
          grounding.addUserPercent(Math.abs(1.0 - value) * 100.0);
          grounding.addUserPercent(value * 100.0);
        }
      }
    }

    MlServicePort.WhatIfResult res = mlService.whatIf(fid, week, commands);
    grounding.addFamilyId(fid.value());
    grounding.addIgnoredToken(res.modelVersion());
    grounding.addBare(res.baselineRawScore());
    grounding.addFraction(res.baselineCalibratedProb());
    grounding.addBare(res.counterfactualRawScore());
    grounding.addFraction(res.counterfactualCalibratedProb());
    grounding.addBare(res.deltaRawScore());
    grounding.addFraction(res.deltaCalibratedProb());

    Map<String, Object> payload = new LinkedHashMap<>();
    payload.put("family_id", fid.value());
    payload.put("week_start", week.toString());
    payload.put("horizon_weeks", FIXED_HORIZON_WEEKS);
    payload.put("model_version", res.modelVersion());
    payload.put("baseline_raw_score_log_odds", res.baselineRawScore());
    payload.put("baseline_calibrated_prob", res.baselineCalibratedProb());
    payload.put("counterfactual_raw_score_log_odds", res.counterfactualRawScore());
    payload.put("counterfactual_calibrated_prob", res.counterfactualCalibratedProb());
    payload.put("delta_raw_score_log_odds", res.deltaRawScore());
    payload.put("delta_calibrated_prob", res.deltaCalibratedProb());
    payload.put("disclaimer", "Model sensitivity analysis, not causal effect.");

    return new ToolExecutionResult(
        true,
        "Ran sensitivity what-if for " + fid.value() + " (" + commands.size() + " edits)",
        SimpleJson.canonical(payload),
        false,
        true,
        res.modelVersion(),
        false);
  }

  private ToolExecutionResult execCompareFamilies(
      Map<String, Object> args, NumericGroundingVerifier.GroundingContext.Builder grounding) {
    Object rawIds = args.get("ids");
    if (!(rawIds instanceof List<?> idList) || idList.size() < 2 || idList.size() > 5) {
      throw new IllegalArgumentException("ids must contain between 2 and 5 family IDs");
    }
    LocalDate week = resolveWeekOrLatest(args.get("week"));
    String activeMv = store.findActiveModelVersion().orElse("unknown");
    grounding.addIgnoredToken(activeMv);
    grounding.addListLength(idList.size());

    List<Map<String, Object>> compared = new ArrayList<>();
    for (Object idObj : idList) {
      ProductFamilyId fid = new ProductFamilyId(String.valueOf(idObj));
      HeatCheckApplicationService.FamilyDetail detail = appService.getFamilyDetail(fid);
      WeeklyRiskScore match =
          detail.timeline().stream()
              .filter(s -> s.weekStart().equals(week))
              .findFirst()
              .orElseThrow(
                  () -> new NotFoundException("No score for " + fid.value() + " at " + week));
      grounding.addFamilyId(fid.value());
      grounding.addBare(match.rank());
      grounding.addBare(match.rawScore());
      grounding.addFraction(match.calibratedProb());

      Map<String, Object> cm = new LinkedHashMap<>();
      cm.put("family_id", fid.value());
      cm.put("name", PromptSanitizer.sanitizeText(detail.family().name()));
      cm.put("week_start", week.toString());
      cm.put("rank", match.rank());
      cm.put("raw_score_log_odds", match.rawScore());
      cm.put("calibrated_prob", match.calibratedProb());
      cm.put("is_flagged", match.isFlagged());
      compared.add(cm);
    }

    Map<String, Object> payload = new LinkedHashMap<>();
    payload.put("week_start", week.toString());
    payload.put("horizon_weeks", FIXED_HORIZON_WEEKS);
    payload.put("model_version", activeMv);
    payload.put("families", compared);

    return new ToolExecutionResult(
        true,
        "Compared " + compared.size() + " families for week " + week,
        SimpleJson.canonical(payload),
        false,
        false,
        activeMv,
        false);
  }

  private ToolExecutionResult execGetModelMetrics(
      NumericGroundingVerifier.GroundingContext.Builder grounding) {
    String mv = store.findActiveModelVersion().orElse("unknown");
    String latestWeek = store.findLatestScoredWeek().map(LocalDate::toString).orElse("none");
    grounding.addIgnoredToken(mv);
    grounding.addBare(FIXED_HORIZON_WEEKS);

    Map<String, Object> payload = new LinkedHashMap<>();
    payload.put("active_model_version", mv);
    payload.put("latest_scored_week", latestWeek);
    payload.put("horizon_weeks", FIXED_HORIZON_WEEKS);
    payload.put("drift_status", "OK");

    return new ToolExecutionResult(
        true,
        "Loaded model metrics for " + mv,
        SimpleJson.canonical(payload),
        false,
        false,
        mv,
        false);
  }

  private LocalDate parseOptionalWeek(Object raw) {
    String s = asString(raw);
    return (s == null || s.isBlank()) ? null : LocalDate.parse(s);
  }

  private LocalDate resolveWeekOrLatest(Object raw) {
    LocalDate parsed = parseOptionalWeek(raw);
    if (parsed != null) {
      return parsed;
    }
    return store
        .findLatestScoredWeek()
        .orElseThrow(() -> new NotFoundException("No scored weeks available yet"));
  }

  private static String asString(Object o) {
    return o == null ? null : String.valueOf(o);
  }

  private static double asDouble(Object o, double fallback) {
    if (o instanceof Number n) {
      return n.doubleValue();
    }
    if (o instanceof String s && !s.isBlank()) {
      return Double.parseDouble(s);
    }
    return fallback;
  }

  private static int asInt(Object o, int fallback) {
    if (o instanceof Number n) {
      return n.intValue();
    }
    if (o instanceof String s && !s.isBlank()) {
      return Integer.parseInt(s);
    }
    return fallback;
  }

  public record ToolExecutionResult(
      boolean ok,
      String summary,
      String deterministicPayloadJson,
      boolean stale,
      boolean wasWhatIf,
      String activeModelVersion,
      boolean unknownTool) {}
}
