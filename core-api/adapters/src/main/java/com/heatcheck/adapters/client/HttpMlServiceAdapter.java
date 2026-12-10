package com.heatcheck.adapters.client;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.MlServicePort;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

/**
 * HTTP client calling ml-service /explain and /whatif using (family_id, week) DTOs (ADR-0014).
 * Resilience4j circuit breaker, jittered retries, and stale fallback wrap this adapter in Phase 4b.
 */
@Component
public class HttpMlServiceAdapter implements MlServicePort {

  private final RestClient restClient;
  private final ObjectMapper objectMapper;

  public HttpMlServiceAdapter(
      @Value("${heatcheck.ml-service.base-url:http://localhost:8001}") String baseUrl,
      ObjectMapper objectMapper) {
    this.restClient = RestClient.builder().baseUrl(baseUrl).build();
    this.objectMapper = objectMapper;
  }

  @Override
  public ExplanationResult explain(ProductFamilyId familyId, LocalDate weekStart, int topK) {
    MlExplainRequest req = new MlExplainRequest(familyId.value(), weekStart.toString(), topK);
    MlExplainResponse resp =
        restClient
            .post()
            .uri("/explain")
            .contentType(MediaType.APPLICATION_JSON)
            .body(req)
            .retrieve()
            .body(MlExplainResponse.class);
    if (resp == null) {
      throw new IllegalStateException("Empty response from ml-service /explain");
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
        restClient
            .post()
            .uri("/whatif")
            .contentType(MediaType.APPLICATION_JSON)
            .body(req)
            .retrieve()
            .body(MlWhatIfResponse.class);
    if (resp == null) {
      throw new IllegalStateException("Empty response from ml-service /whatif");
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
