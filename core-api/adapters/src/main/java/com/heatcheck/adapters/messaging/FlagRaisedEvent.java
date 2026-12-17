package com.heatcheck.adapters.messaging;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import java.util.List;

/**
 * Deserialized representation of a {@code FlagRaised} event on {@code heatcheck.flags.v1}. Unknown
 * additive fields are ignored for forward compatibility (ADR-0020).
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record FlagRaisedEvent(
    String schema_version,
    String event_id,
    String family_id,
    String week_start,
    Double raw_score,
    Double calibrated_prob,
    Integer rank,
    String model_version,
    List<ReasonPayload> top_reasons,
    String produced_at) {

  @JsonIgnoreProperties(ignoreUnknown = true)
  public record ReasonPayload(
      String feature,
      Double value,
      double contribution,
      String unit,
      String direction,
      String text) {}
}
