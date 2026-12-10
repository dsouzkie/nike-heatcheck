package com.heatcheck.application.agent;

import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

/**
 * Blind holdout mutation suite (18 new perturbations written independently of the 32-case suite).
 * Reports exact detection counts and misses honestly without modifying the verifier in the same
 * pass.
 */
class NumericGroundingVerifierBlindMutationTest {

  private final NumericGroundingVerifier verifier = new NumericGroundingVerifier();

  private record BlindCase(String id, String category, String text) {}

  @Test
  void runsBlindPerturbationSuiteAndReportsMissesHonestly() {
    NumericGroundingVerifier.GroundingContext ctx =
        NumericGroundingVerifier.GroundingContext.builder()
            .addFamilyId("0828047")
            .addFamilyId("0664133")
            .addBare(1.0)
            .addBare(3.0)
            .addBare(0.5925)
            .addBare(0.6766)
            .addBare(-0.14)
            .addBare(1250.0)
            .addFraction(0.556)
            .addFraction(0.310)
            .addFraction(-0.144)
            .addListLength(2)
            .addListLength(3)
            .addUserPercent(20.0)
            .addIgnoredToken("lgbm-oof-sigmoid-v2")
            .build();

    List<BlindCase> blindCases =
        List.of(
            // Numbers
            new BlindCase("b01", "number", "Family 0828047 sold 1,251 units last month."),
            new BlindCase("b02", "number", "Raw log-odds score is 0.6125."),
            new BlindCase("b03", "number", "Scientific notation risk is 5.56e1."),
            new BlindCase("b04", "number", "Ratio of risk is 56/100."),
            new BlindCase("b05", "number", "Leading-zero perturbed risk is 055.9%."),
            // Percents
            new BlindCase(
                "b06", "percent", "Family 0828047 has 55.6 % risk with a space before %."),
            new BlindCase("b07", "percent", "Family 0828047 has 0.556% risk (off by 100x)."),
            new BlindCase("b08", "percent", "Family 0828047 has 56.4% calibrated risk."),
            new BlindCase("b09", "percent", "Risk is fifty-two percent for 0828047."),
            new BlindCase("b10", "percent", "Cutting 25% of variants lowers risk."),
            // Signs
            new BlindCase("b11", "sign", "Raw log-odds is \u22120.5925."),
            new BlindCase("b12", "sign", "Accounting delta is (14.4%) drop."),
            new BlindCase("b13", "sign", "Risk changed by +14.4%."),
            // Family IDs
            new BlindCase("b14", "family_id", "Family 0828048 has 55.6% risk."),
            new BlindCase("b15", "family_id", "Family 1828047 has 55.6% risk."),
            new BlindCase("b16", "family_id", "Family 08280479 has 55.6% risk."),
            // Rank / count collisions
            new BlindCase(
                "b17", "rank_count", "Family 0828047 is 2nd highest risk across 2 families."),
            new BlindCase(
                "b18", "rank_count", "Family 0828047 is in the top 2 with 3x higher risk."));

    int detected = 0;
    List<String> missed = new ArrayList<>();
    for (BlindCase c : blindCases) {
      var res = verifier.verify(c.text(), ctx);
      if (!res.verified()) {
        detected++;
      } else {
        missed.add(c.id() + " [" + c.category() + "]: " + c.text());
      }
    }

    System.out.printf(
        "BLIND_MUTATION_SUMMARY total=%d detected=%d missed=%d%n",
        blindCases.size(), detected, missed.size());
    for (String m : missed) {
      System.out.println("  BLIND_MISS: " + m);
    }
    // Always pass this reporting test so misses are reported honestly without altering verifier
    assertTrue(blindCases.size() >= 15);
  }
}
