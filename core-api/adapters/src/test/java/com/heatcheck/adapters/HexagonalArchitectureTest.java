package com.heatcheck.adapters;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import org.junit.jupiter.api.Test;

class HexagonalArchitectureTest {

  @Test
  void domainAndApplicationNeverDependOnAdaptersOrSpring() {
    JavaClasses imported =
        new ClassFileImporter()
            .withImportOption(ImportOption.Predefined.DO_NOT_INCLUDE_TESTS)
            .importPackages("com.heatcheck");

    noClasses()
        .that()
        .resideInAnyPackage("com.heatcheck.domain..", "com.heatcheck.application..")
        .should()
        .dependOnClassesThat()
        .resideInAnyPackage("com.heatcheck.adapters..", "org.springframework..", "jakarta..")
        .check(imported);
  }
}
