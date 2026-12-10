package com.heatcheck.application.agent;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;
import org.junit.jupiter.api.Test;

/**
 * Verifier mutation test suite (ADR-0024): measures exact false-positive rate on known-good
 * grounded answers and detection rate on systematically perturbed answers (numbers, signs,
 * percent-vs-bare confusions, and ungrounded family IDs).
 */
class NumericGroundingVerifierMutationTest {

  private final NumericGroundingVerifier verifier = new NumericGroundingVerifier();

  private record Case(String label, String text, NumericGroundingVerifier.GroundingContext ctx) {}

  @Test
  void measuresFalsePositiveRateOnGoodAnswersAndDetectionRateOnMutations() {
    NumericGroundingVerifier.GroundingContext ctx1 =
        NumericGroundingVerifier.GroundingContext.builder()
            .addFamilyId("0828047")
            .addFamilyId("0664133")
            .addBare(1.0)
            .addBare(3.0)
            .addBare(0.5925)
            .addBare(0.6766)
            .addBare(0.5473)
            .addBare(-0.14)
            .addBare(1250.0)
            .addFraction(0.556)
            .addFraction(0.412)
            .addFraction(0.310)
            .addFraction(-0.144)
            .addListLength(2)
            .addListLength(3)
            .addUserPercent(20.0)
            .addIgnoredToken("lgbm-oof-sigmoid-v2")
            .build();

    List<Case> goodAnswers =
        List.of(
            new Case(
                "g01",
                "Family 0828047 is ranked 1 with 55.6% calibrated risk on 2020-05-25.",
                ctx1),
            new Case("g02", "Its raw log-odds score is 0.5925 under lgbm-oof-sigmoid-v2.", ctx1),
            new Case("g03", "Top driver adds +0.68 log-odds across 3 reasons.", ctx1),
            new Case("g04", "Second driver adds +0.55 log-odds over the 4-week horizon.", ctx1),
            new Case("g05", "Cutting 20% of variants lowers risk from 55.6% to 41.2%.", ctx1),
            new Case("g06", "Delta calibrated probability is -14.4% (-0.14 log-odds).", ctx1),
            new Case("g07", "Using Unicode minus: \u22120.14 log-odds change.", ctx1),
            new Case("g08", "Family 0664133 is ranked 3 at 31.0% calibrated risk.", ctx1),
            new Case("g09", "Comparison: 0828047 (55.6%) is higher than 0664133 (31.0%).", ctx1),
            new Case("g10", "Sales volume reached 1,250 units in the trailing window.", ctx1),
            new Case("g11", "Risk across the two families spans the 31.0-55.6% range.", ctx1),
            new Case("g12", "There are three key SHAP drivers for 0828047.", ctx1),
            new Case("g13", "1. Family 0828047: 55.6% risk.\n2. Family 0664133: 31.0% risk.", ctx1),
            new Case("g14", "Calibrated probability expressed as decimal is 0.556.", ctx1),
            new Case("g15", "Counterfactual probability is 0.412 after the 20% cut.", ctx1),
            new Case("g16", "Model lgbm-oof-sigmoid-v2 uses a fixed 4-week horizon.", ctx1),
            new Case("g17", "No markdown risk guarantee is implied for 0828047.", ctx1),
            new Case("g18", "I cannot answer stock price questions outside HeatCheck.", ctx1),
            new Case("g19", "Please specify which product family ID you want explained.", ctx1),
            new Case(
                "g20", "Family 0828047 rank 1 has 55.6% risk vs 0664133 rank 3 at 31.0%.", ctx1));

    int falsePositives = 0;
    for (Case c : goodAnswers) {
      var r = verifier.verify(c.text(), c.ctx());
      if (!r.verified()) {
        falsePositives++;
        System.out.println("FALSE POSITIVE on " + c.label() + ": " + r);
      }
    }

    List<Case> mutatedAnswers =
        List.of(
            // Percent perturbations
            new Case("m01", "Family 0828047 has 57.1% calibrated risk.", ctx1),
            new Case("m02", "Family 0828047 has 0.00% calibrated risk.", ctx1),
            new Case("m03", "Family 0828047 has 3% calibrated risk.", ctx1), // rank=3 trap!
            new Case("m04", "Family 0828047 has 1% calibrated risk.", ctx1), // rank=1 trap!
            new Case("m05", "Family 0664133 has 29.0% calibrated risk.", ctx1),
            new Case("m06", "Counterfactual risk drops to 38.5%.", ctx1),
            new Case("m07", "Delta calibrated probability is -18.0%.", ctx1),
            new Case("m08", "Family 0828047 has zero percent risk.", ctx1),
            new Case("m09", "Risk spans 25-60%.", ctx1),
            new Case("m10", "Cutting 35% of variants lowers risk to 41.2%.", ctx1),
            // Bare number perturbations (including listLengthCounts={2,3} collision traps m11, m31,
            // m32)
            new Case("m11", "Family 0828047 is ranked 2.", ctx1),
            new Case("m12", "Family 0664133 is ranked 4.", ctx1),
            new Case("m13", "Raw log-odds score is 0.8500.", ctx1),
            new Case("m14", "Top driver adds +0.92 log-odds.", ctx1),
            new Case("m15", "Sales volume reached 1,300 units.", ctx1),
            new Case("m16", "There are five key SHAP drivers.", ctx1),
            new Case("m17", "Delta log-odds is -0.35.", ctx1),
            new Case("m18", "Second driver adds +0.40 log-odds.", ctx1),
            new Case("m31", "Family 0828047 has risk score 2.", ctx1),
            new Case("m32", "Family 0828047 moved up by 2.", ctx1),
            // Sign flips
            new Case("m19", "Top driver subtracts -0.68 log-odds.", ctx1),
            new Case("m20", "Second driver subtracts -0.55 log-odds.", ctx1),
            new Case("m21", "Delta log-odds is +0.14.", ctx1),
            new Case("m22", "Delta calibrated probability is +14.4%.", ctx1),
            new Case("m23", "Using Unicode minus: \u22120.68 log-odds.", ctx1),
            // Ungrounded family IDs
            new Case("m24", "Family 0123456 has 55.6% risk.", ctx1),
            new Case("m25", "Compare 0828047 with 0999888 at 31.0%.", ctx1),
            new Case("m26", "Family 0555555 is ranked 1.", ctx1),
            new Case("m27", "Family 0777777 is unaffected.", ctx1),
            new Case("m28", "Both 0828047 and 0444444 are flagged.", ctx1),
            new Case("m29", "Family 0333333 has 0.5925 log-odds.", ctx1),
            new Case("m30", "Family 0222222 dropped to 41.2%.", ctx1));

    int detected = 0;
    for (Case c : mutatedAnswers) {
      var r = verifier.verify(c.text(), c.ctx());
      if (!r.verified()) {
        detected++;
      } else {
        System.out.println("MISSED MUTATION on " + c.label() + ": " + c.text());
      }
    }

    System.out.printf(
        "VERIFIER_MUTATION_SUMMARY good=%d false_positives=%d mutated=%d detected=%d%n",
        goodAnswers.size(), falsePositives, mutatedAnswers.size(), detected);
    assertEquals(0, falsePositives, "Expected 0 false positives on known-good answers");
    assertEquals(
        mutatedAnswers.size(),
        detected,
        "Expected 100% detection on all " + mutatedAnswers.size() + " mutated answers");
  }
}
