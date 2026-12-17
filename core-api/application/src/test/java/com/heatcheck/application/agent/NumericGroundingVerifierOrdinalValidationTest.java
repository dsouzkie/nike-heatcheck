package com.heatcheck.application.agent;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;
import org.junit.jupiter.api.Test;

/**
 * Post-fix validation suite (10 new ordinal/rank cases) reported separately from the tuned 32-case
 * suite and the pre-fix 18-case blind suite (17/18).
 */
class NumericGroundingVerifierOrdinalValidationTest {

  private final NumericGroundingVerifier verifier = new NumericGroundingVerifier();

  private record OrdinalCase(String id, String text, boolean expectVerified) {}

  @Test
  void validatesTenNewOrdinalAndRankCasesPostFix() {
    NumericGroundingVerifier.GroundingContext ctx =
        NumericGroundingVerifier.GroundingContext.builder()
            .addFamilyId("0828047")
            .addFamilyId("0664133")
            .addRank(1)
            .addRank(7)
            .addBare(4.0) // active_variants = 4 (not a rank)
            .addBare(12.0) // weeks_since_first_sale = 12 (not a rank)
            .addListLength(2) // 2 families (not a rank)
            .addListLength(3) // 3 reasons (not a rank)
            .addFraction(0.556)
            .build();

    List<OrdinalCase> cases =
        List.of(
            new OrdinalCase("o01", "Family 0828047 is 1st overall at 55.6% risk.", true),
            new OrdinalCase("o02", "Family 0664133 sits in 7th place this week.", true),
            new OrdinalCase("o03", "Family 0828047 is 2nd highest risk across 2 families.", false),
            new OrdinalCase("o04", "Family 0828047 is 3rd on the list with 3 reasons.", false),
            new OrdinalCase("o05", "Family 0828047 is 4th highest risk.", false),
            new OrdinalCase("o06", "Family 0828047 is 12th in the catalog.", false),
            new OrdinalCase("o07", "Family 0828047 dropped to 21st place.", false),
            new OrdinalCase("o08", "Family 0664133 moved into 22nd place.", false),
            new OrdinalCase("o09", "Family 0664133 is 23rd overall.", false),
            new OrdinalCase("o10", "Family 0828047 is 10th out of 2 families.", false));

    int passed = 0;
    for (OrdinalCase c : cases) {
      boolean actual = verifier.verify(c.text(), ctx).verified();
      if (actual == c.expectVerified()) {
        passed++;
      } else {
        System.out.println("ORDINAL_VALIDATION_MISMATCH " + c.id() + ": " + c.text());
      }
    }
    System.out.printf("ORDINAL_POSTFIX_SUMMARY total=%d passed=%d%n", cases.size(), passed);
    assertEquals(cases.size(), passed);
  }
}
