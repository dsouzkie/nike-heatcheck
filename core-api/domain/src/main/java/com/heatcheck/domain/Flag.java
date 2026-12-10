package com.heatcheck.domain;

import java.time.Instant;
import java.time.LocalDate;
import java.util.Objects;
import java.util.UUID;

public record Flag(
    UUID id,
    UUID eventId,
    ProductFamilyId familyId,
    LocalDate weekStart,
    String modelVersion,
    FlagStatus status,
    String dispositionNote,
    String updatedBy,
    Instant updatedAt) {

  public Flag {
    Objects.requireNonNull(id, "id must not be null");
    Objects.requireNonNull(eventId, "eventId must not be null");
    Objects.requireNonNull(familyId, "familyId must not be null");
    Objects.requireNonNull(weekStart, "weekStart must not be null");
    Objects.requireNonNull(status, "status must not be null");
    Objects.requireNonNull(updatedAt, "updatedAt must not be null");
    if (modelVersion == null || modelVersion.isBlank()) {
      throw new IllegalArgumentException("modelVersion must not be blank");
    }
  }

  public static Flag raiseNew(
      UUID id,
      UUID eventId,
      ProductFamilyId familyId,
      LocalDate weekStart,
      String modelVersion,
      Instant now) {
    return new Flag(
        id, eventId, familyId, weekStart, modelVersion, FlagStatus.NEW, null, null, now);
  }

  public Flag transitionTo(FlagStatus nextStatus, String note, String actor, Instant now) {
    Objects.requireNonNull(nextStatus, "nextStatus must not be null");
    if (nextStatus == FlagStatus.NEW) {
      throw new InvalidTransitionException("Cannot transition a flag back to NEW");
    }
    if (nextStatus == FlagStatus.DISMISSED && (note == null || note.isBlank())) {
      throw new InvalidTransitionException("Dismissing a flag requires a non-blank reason note");
    }
    if (actor == null || actor.isBlank()) {
      throw new IllegalArgumentException("actor must not be blank");
    }
    return new Flag(id, eventId, familyId, weekStart, modelVersion, nextStatus, note, actor, now);
  }

  /**
   * On redelivered FlagRaised events or model reruns, preserve planner workflow status so
   * ACKNOWLEDGED/DISMISSED/RESOLVED flags are never reset to NEW (ADR-0017).
   */
  public Flag onRedelivery(String incomingModelVersion) {
    if (status != FlagStatus.NEW) {
      return this;
    }
    return new Flag(
        id,
        eventId,
        familyId,
        weekStart,
        incomingModelVersion,
        status,
        dispositionNote,
        updatedBy,
        updatedAt);
  }
}
