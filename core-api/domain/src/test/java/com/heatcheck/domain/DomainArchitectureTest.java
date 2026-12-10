package com.heatcheck.domain;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import org.junit.jupiter.api.Test;

class DomainArchitectureTest {

  @Test
  void domainHasZeroExternalFrameworkDependencies() {
    JavaClasses imported =
        new ClassFileImporter()
            .withImportOption(ImportOption.Predefined.DO_NOT_INCLUDE_TESTS)
            .importPackages("com.heatcheck.domain");

    classes()
        .that()
        .resideInAPackage("com.heatcheck.domain..")
        .should()
        .onlyDependOnClassesThat()
        .resideInAnyPackage("java..", "com.heatcheck.domain..")
        .check(imported);
  }
}
