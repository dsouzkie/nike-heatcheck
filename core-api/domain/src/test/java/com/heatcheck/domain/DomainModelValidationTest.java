package com.heatcheck.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.time.Instant;
import java.time.LocalDate;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class DomainModelValidationTest {

  @Test
  void weeklyRiskScoreValidatesBoundsAndRank() {
    WeeklyRiskScore valid =
        new WeeklyRiskScore(
            new ProductFamilyId("0828047"),
            LocalDate.of(2020, 5, 25),
            0.72,
            0.31,
            1,
            true,
            "lgbm-oof-sigmoid-v2");
    assertEquals(1, valid.rank());

    assertThrows(
        IllegalArgumentException.class,
        () ->
            new WeeklyRiskScore(
                new ProductFamilyId("0828047"),
                LocalDate.of(2020, 5, 25),
                1.5,
                0.31,
                1,
                true,
                "v2"));
    assertThrows(
        IllegalArgumentException.class,
        () ->
            new WeeklyRiskScore(
                new ProductFamilyId("0828047"),
                LocalDate.of(2020, 5, 25),
                0.5,
                0.31,
                0,
                true,
                "v2"));
  }

  @Test
  void validatesCoreRecordsAndExceptions() {
    ProductFamily fam =
        new ProductFamily(new ProductFamilyId("0828047"), "Denim", "Trousers", "Divided");
    assertEquals("Denim", fam.name());

    Reason reason =
        new Reason("pi_w", 0.88, 0.41, "log-odds", "increases_risk", "PI 0.88 (+0.41 log-odds)");
    assertEquals("pi_w", reason.feature());

    Simulation sim =
        new Simulation(
            UUID.randomUUID(),
            "key-1",
            "hash-1",
            new ProductFamilyId("0828047"),
            LocalDate.of(2020, 5, 25),
            0.6,
            0.25,
            0.5,
            0.19,
            "v2",
            "{}",
            Instant.now());
    assertEquals("key-1", sim.idempotencyKey());

    ModelVersion mv = new ModelVersion("v2", LocalDate.of(2020, 5, 25), true, Instant.now());
    assertEquals("v2", mv.version());

    RateLimitExceededException rle = new RateLimitExceededException("too many", 12L);
    assertEquals(12L, rle.retryAfterSeconds());
    assertEquals("not found", new NotFoundException("not found").getMessage());
    assertEquals("conflict", new IdempotencyConflictException("conflict").getMessage());
    assertEquals("down", new MlServiceUnavailableException("down").getMessage());
    assertEquals(
        "down", new MlServiceUnavailableException("down", new RuntimeException("io")).getMessage());
    assertEquals("oob", new InvalidSimulationException("oob").getMessage());
    assertEquals(
        "oob", new InvalidSimulationException("oob", new RuntimeException("422")).getMessage());
    assertEquals(Role.ADMIN, Role.valueOf("ADMIN"));
  }
}
