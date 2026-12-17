package com.heatcheck.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.time.Instant;
import java.time.LocalDate;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class FlagTest {

  @Test
  void transitionsAndPreservesWorkflowStatusOnRedelivery() {
    Instant t0 = Instant.parse("2020-05-25T10:00:00Z");
    Instant t1 = Instant.parse("2020-05-26T10:00:00Z");
    Flag flag =
        Flag.raiseNew(
            UUID.randomUUID(),
            UUID.randomUUID(),
            new ProductFamilyId("0828047"),
            LocalDate.of(2020, 5, 25),
            "lgbm-oof-sigmoid-v2",
            t0);

    Flag acked = flag.transitionTo(FlagStatus.ACKNOWLEDGED, "Reviewing colorways", "planner1", t1);
    assertEquals(FlagStatus.ACKNOWLEDGED, acked.status());

    // Redelivery must NEVER reset ACKNOWLEDGED back to NEW
    Flag afterRedelivery = acked.onRedelivery("lgbm-oof-sigmoid-v3");
    assertEquals(FlagStatus.ACKNOWLEDGED, afterRedelivery.status());
    assertEquals("Reviewing colorways", afterRedelivery.dispositionNote());

    Flag dismissed =
        acked.transitionTo(FlagStatus.DISMISSED, "Planned seasonal promo", "planner1", t1);
    assertEquals(FlagStatus.DISMISSED, dismissed.onRedelivery("lgbm-oof-sigmoid-v3").status());
  }

  @Test
  void rejectsTransitionToNewAndDismissWithoutReason() {
    Instant t0 = Instant.parse("2020-05-25T10:00:00Z");
    Flag flag =
        Flag.raiseNew(
            UUID.randomUUID(),
            UUID.randomUUID(),
            new ProductFamilyId("0828047"),
            LocalDate.of(2020, 5, 25),
            "lgbm-oof-sigmoid-v2",
            t0);

    assertThrows(
        InvalidTransitionException.class,
        () -> flag.transitionTo(FlagStatus.NEW, "reset", "planner1", t0));
    assertThrows(
        InvalidTransitionException.class,
        () -> flag.transitionTo(FlagStatus.DISMISSED, "   ", "planner1", t0));
  }
}
