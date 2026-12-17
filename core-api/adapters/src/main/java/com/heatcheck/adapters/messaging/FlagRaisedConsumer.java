package com.heatcheck.adapters.messaging;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import java.time.Clock;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

/**
 * Idempotent Kafka consumer for {@code heatcheck.flags.v1} (ADR-0017, ADR-0020).
 *
 * <ul>
 *   <li>Ignores unknown additive JSON fields.
 *   <li>Routes malformed JSON and unsupported major {@code schema_version} directly to {@code
 *       heatcheck.flags.v1.dlt}.
 *   <li>Retries with exponential backoff when the parent {@code weekly_scores} row is missing.
 *   <li>Deduplicates on {@code event_id} and never resets {@code ACKNOWLEDGED}/{@code DISMISSED}
 *       flags back to {@code NEW}.
 * </ul>
 */
@Component
@ConditionalOnProperty(
    name = "heatcheck.kafka.enabled",
    havingValue = "true",
    matchIfMissing = true)
public class FlagRaisedConsumer {

  private final ObjectMapper objectMapper;
  private final ScoreStorePort store;
  private final Clock clock;

  public FlagRaisedConsumer(ObjectMapper objectMapper, ScoreStorePort store, Clock clock) {
    this.objectMapper = objectMapper;
    this.store = store;
    this.clock = clock;
  }

  @KafkaListener(
      topics = "${heatcheck.kafka.flags-topic:heatcheck.flags.v1}",
      groupId = "${heatcheck.kafka.group-id:heatcheck-core-api}",
      containerFactory = "flagKafkaListenerContainerFactory")
  public void onMessage(String payload) {
    handleRawMessage(payload);
  }

  public void handleRawMessage(String payload) {
    if (payload == null || payload.isBlank()) {
      throw new NonRetryableFlagEventException("Empty FlagRaised payload");
    }
    FlagRaisedEvent event;
    try {
      event = objectMapper.readValue(payload, FlagRaisedEvent.class);
    } catch (Exception ex) {
      throw new NonRetryableFlagEventException("Malformed FlagRaised JSON: " + ex.getMessage(), ex);
    }

    validateMajorSchemaVersion(event.schema_version());
    if (event.event_id() == null
        || event.family_id() == null
        || event.week_start() == null
        || event.model_version() == null) {
      throw new NonRetryableFlagEventException("Missing required fields in FlagRaised event");
    }

    UUID eventId;
    LocalDate weekStart;
    ProductFamilyId familyId;
    try {
      eventId = UUID.fromString(event.event_id());
      weekStart = LocalDate.parse(event.week_start());
      familyId = new ProductFamilyId(event.family_id());
    } catch (Exception ex) {
      throw new NonRetryableFlagEventException(
          "Invalid field format in FlagRaised event: " + ex.getMessage(), ex);
    }

    if (!store.weeklyScoreExists(familyId, weekStart, event.model_version())) {
      throw new MissingParentScoreException(
          "Parent weekly_scores row missing for family="
              + familyId.value()
              + ", week="
              + weekStart
              + ", model_version="
              + event.model_version());
    }

    List<Reason> reasons =
        event.top_reasons() == null
            ? List.of()
            : event.top_reasons().stream()
                .map(
                    r ->
                        new Reason(
                            r.feature(),
                            r.value(),
                            r.contribution(),
                            r.unit() != null ? r.unit() : "log-odds",
                            r.direction(),
                            r.text()))
                .toList();

    store.upsertFlagFromEvent(
        eventId, familyId, weekStart, event.model_version(), reasons, clock.instant());
  }

  static void validateMajorSchemaVersion(String schemaVersion) {
    if (schemaVersion == null || schemaVersion.isBlank()) {
      throw new NonRetryableFlagEventException("Missing schema_version");
    }
    String[] parts = schemaVersion.split("\\.");
    int major;
    try {
      major = Integer.parseInt(parts[0]);
    } catch (NumberFormatException ex) {
      throw new NonRetryableFlagEventException("Unparseable schema_version: " + schemaVersion, ex);
    }
    if (major != 1) {
      throw new NonRetryableFlagEventException(
          "Unsupported major schema_version: " + schemaVersion + " (expected 1.x)");
    }
  }
}
