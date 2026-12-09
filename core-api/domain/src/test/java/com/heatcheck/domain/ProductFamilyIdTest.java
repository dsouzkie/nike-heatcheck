package com.heatcheck.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

class ProductFamilyIdTest {

  @Test
  void acceptsNonBlankValue() {
    ProductFamilyId id = new ProductFamilyId("0706016");
    assertEquals("0706016", id.value());
  }

  @Test
  void rejectsBlankValue() {
    assertThrows(IllegalArgumentException.class, () -> new ProductFamilyId("   "));
  }
}
