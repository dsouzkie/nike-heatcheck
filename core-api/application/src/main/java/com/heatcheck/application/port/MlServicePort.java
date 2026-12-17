package com.heatcheck.application.port;

import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import java.time.LocalDate;
import java.util.List;

public interface MlServicePort {

  ExplanationResult explain(ProductFamilyId familyId, LocalDate weekStart, int topK);

  WhatIfResult whatIf(
      ProductFamilyId familyId, LocalDate weekStart, List<FeatureEditCommand> edits);

  record ExplanationResult(
      double rawScore,
      double calibratedProb,
      String modelVersion,
      List<Reason> reasons,
      boolean stale) {}

  record FeatureEditCommand(String feature, String mode, double value) {}

  record WhatIfResult(
      double baselineRawScore,
      double baselineCalibratedProb,
      double counterfactualRawScore,
      double counterfactualCalibratedProb,
      double deltaRawScore,
      double deltaCalibratedProb,
      String modelVersion,
      String disclaimer,
      String rawResponseJson) {}
}
