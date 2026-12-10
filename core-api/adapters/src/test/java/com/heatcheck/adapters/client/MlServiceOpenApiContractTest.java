package com.heatcheck.adapters.client;

import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.lang.reflect.RecordComponent;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Set;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

/**
 * Contract test verifying core-api's ml-service client DTO shapes and paths match committed
 * ml-service/openapi.json (ADR-0014).
 */
class MlServiceOpenApiContractTest {

  private final ObjectMapper mapper = new ObjectMapper();

  @Test
  void clientDtosAndPathsMatchCommittedMlServiceOpenApi() throws Exception {
    Path openApiPath = Path.of("..", "..", "ml-service", "openapi.json").normalize();
    JsonNode root = mapper.readTree(openApiPath.toFile());

    JsonNode paths = root.get("paths");
    assertTrue(paths.has("/explain"), "Missing /explain path in ml-service openapi.json");
    assertTrue(paths.has("/whatif"), "Missing /whatif path in ml-service openapi.json");
    assertTrue(paths.has("/score"), "Missing /score path in ml-service openapi.json");

    JsonNode schemas = root.get("components").get("schemas");
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlExplainRequest.class, schemas.get("ExplainRequest"));
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlExplainResponse.class, schemas.get("ExplainResponse"));
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlReasonDto.class, schemas.get("ReasonResponse"));
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlWhatIfRequest.class, schemas.get("WhatIfRequest"));
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlWhatIfResponse.class, schemas.get("WhatIfResponse"));
    assertDtoFieldsSubsetOfSchema(
        HttpMlServiceAdapter.MlFeatureEdit.class, schemas.get("FeatureEdit"));
  }

  private void assertDtoFieldsSubsetOfSchema(Class<? extends Record> dto, JsonNode schemaNode) {
    JsonNode props = schemaNode.get("properties");
    Set<String> dtoFields =
        Arrays.stream(dto.getRecordComponents())
            .map(RecordComponent::getName)
            .collect(Collectors.toSet());
    for (String field : dtoFields) {
      assertTrue(
          props.has(field),
          "DTO " + dto.getSimpleName() + " field '" + field + "' missing from OpenAPI schema");
    }
  }
}
