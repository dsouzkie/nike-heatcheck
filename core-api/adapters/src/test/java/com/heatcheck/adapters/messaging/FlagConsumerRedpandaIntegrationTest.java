package com.heatcheck.adapters.messaging;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.application.service.HeatCheckApplicationService;
import com.heatcheck.domain.FlagStatus;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.WeeklyRiskScore;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.ConsumerRecords;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.redpanda.RedpandaContainer;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class FlagConsumerRedpandaIntegrationTest {

  @Container
  static PostgreSQLContainer<?> postgres =
      new PostgreSQLContainer<>("postgres:16-alpine")
          .withDatabaseName("heatcheck")
          .withUsername("heatcheck")
          .withPassword("heatcheck");

  @Container
  static RedpandaContainer redpanda =
      new RedpandaContainer("docker.redpanda.com/redpandadata/redpanda:v24.2.11");

  @Container
  static GenericContainer<?> redis =
      new GenericContainer<>(DockerImageName.parse("redis:7-alpine")).withExposedPorts(6379);

  @DynamicPropertySource
  static void registerProperties(DynamicPropertyRegistry registry) {
    registry.add("spring.datasource.url", postgres::getJdbcUrl);
    registry.add("spring.datasource.username", postgres::getUsername);
    registry.add("spring.datasource.password", postgres::getPassword);
    registry.add("spring.kafka.bootstrap-servers", redpanda::getBootstrapServers);
    registry.add("spring.data.redis.host", redis::getHost);
    registry.add("spring.data.redis.port", () -> redis.getMappedPort(6379));
    registry.add("heatcheck.kafka.retry-max-attempts", () -> "8");
    registry.add("heatcheck.kafka.retry-initial-interval-ms", () -> "200");
    registry.add("heatcheck.kafka.retry-multiplier", () -> "1.5");
  }

  @Autowired private KafkaTemplate<String, String> kafkaTemplate;
  @Autowired private HeatCheckApplicationService appService;
  @Autowired private ScoreStorePort store;
  @Autowired private JdbcTemplate jdbc;
  @Autowired private TestRestTemplate restTemplate;

  @Test
  void consumesRealPhase3FixtureIdempotentlyPreservesDispositionAndIgnoresUnknownFields()
      throws Exception {
    LocalDate week = LocalDate.of(2020, 5, 25);
    appService.importWeeklyScores(
        "lgbm-oof-sigmoid-v2",
        week,
        List.of(
            new WeeklyRiskScore(
                new ProductFamilyId("0828047"),
                week,
                0.5925258857723775,
                0.5559557174667683,
                1,
                true,
                "lgbm-oof-sigmoid-v2")));

    String realFixture =
        new ClassPathResource("fixtures/flag_raised_v1.json")
            .getContentAsString(StandardCharsets.UTF_8);

    // 1. Publish real Phase 3 FlagRaised fixture
    kafkaTemplate.send("heatcheck.flags.v1", "0828047", realFixture).get(10, TimeUnit.SECONDS);

    UUID flagId = awaitFlagId("0828047", week, "lgbm-oof-sigmoid-v2");
    assertNotNull(flagId);
    assertEquals(FlagStatus.NEW, store.findFlagById(flagId).orElseThrow().status());

    // All 3 SHAP reasons from the real fixture were persisted
    List<Reason> reasons =
        store.findStoredReasons(new ProductFamilyId("0828047"), week, "lgbm-oof-sigmoid-v2");
    assertEquals(3, reasons.size());
    assertTrue(store.findUnreconciledFlags(week).isEmpty());

    // 2. Planner acknowledges the flag
    appService.updateFlag(flagId, FlagStatus.ACKNOWLEDGED, "Reviewed inventory", "planner-1");
    assertEquals(FlagStatus.ACKNOWLEDGED, store.findFlagById(flagId).orElseThrow().status());

    // 3. Redeliver exact duplicate AND deliver with a new event_id + unknown additive field
    kafkaTemplate.send("heatcheck.flags.v1", "0828047", realFixture).get(10, TimeUnit.SECONDS);
    String withUnknownField =
        realFixture
            .replace("b6d51058-b576-5f54-8a54-eb41c347cd95", UUID.randomUUID().toString())
            .replace(
                "\"schema_version\": \"1.0\"",
                "\"schema_version\": \"1.1\", \"extra_future_field\": \"ignored\"");
    kafkaTemplate.send("heatcheck.flags.v1", "0828047", withUnknownField).get(10, TimeUnit.SECONDS);

    Thread.sleep(600);
    // Disposition must remain ACKNOWLEDGED (never reset to NEW) and row count must stay 1
    assertEquals(FlagStatus.ACKNOWLEDGED, store.findFlagById(flagId).orElseThrow().status());
    Integer count =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM flags WHERE family_id = '0828047' AND week_start = ?",
            Integer.class,
            java.sql.Date.valueOf(week));
    assertEquals(1, count);
  }

  @Test
  void retriesWhenParentWeeklyScoreIsMissingAndSucceedsOnceParentLands() throws Exception {
    LocalDate week = LocalDate.of(2020, 5, 18);
    String eventJson =
        """
        {
          "schema_version": "1.0",
          "event_id": "%s",
          "family_id": "0777001",
          "week_start": "2020-05-18",
          "raw_score": 0.65,
          "calibrated_prob": 0.44,
          "rank": 3,
          "model_version": "lgbm-oof-sigmoid-v2",
          "top_reasons": []
        }
        """
            .formatted(UUID.randomUUID());

    // Schedule parent score import 300ms AFTER publishing the event
    var scheduler = Executors.newSingleThreadScheduledExecutor();
    try {
      scheduler.schedule(
          () ->
              appService.importWeeklyScores(
                  "lgbm-oof-sigmoid-v2",
                  week,
                  List.of(
                      new WeeklyRiskScore(
                          new ProductFamilyId("0777001"),
                          week,
                          0.65,
                          0.44,
                          3,
                          true,
                          "lgbm-oof-sigmoid-v2"))),
          300,
          TimeUnit.MILLISECONDS);

      kafkaTemplate.send("heatcheck.flags.v1", "0777001", eventJson).get(10, TimeUnit.SECONDS);

      UUID flagId = awaitFlagId("0777001", week, "lgbm-oof-sigmoid-v2");
      assertNotNull(flagId, "Consumer should have retried until parent weekly_scores landed");
    } finally {
      scheduler.shutdownNow();
    }
  }

  @Test
  void routesPoisonPillAndUnknownMajorSchemaVersionToDlt() throws Exception {
    String poisonPill = "{not-valid-json-at-all";
    String v2Event =
        """
        {
          "schema_version": "2.0",
          "event_id": "%s",
          "family_id": "0777002",
          "week_start": "2020-05-25",
          "raw_score": 0.5,
          "calibrated_prob": 0.3,
          "rank": 4,
          "model_version": "lgbm-oof-sigmoid-v2"
        }
        """
            .formatted(UUID.randomUUID());

    kafkaTemplate.send("heatcheck.flags.v1", "bad-1", poisonPill).get(10, TimeUnit.SECONDS);
    kafkaTemplate.send("heatcheck.flags.v1", "bad-2", v2Event).get(10, TimeUnit.SECONDS);

    Map<String, Object> props =
        Map.of(
            ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG,
            redpanda.getBootstrapServers(),
            ConsumerConfig.GROUP_ID_CONFIG,
            "dlt-verifier-" + UUID.randomUUID(),
            ConsumerConfig.AUTO_OFFSET_RESET_CONFIG,
            "earliest",
            ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class,
            ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class);

    int dltFound = 0;
    boolean sawPoison = false;
    boolean sawV2 = false;
    try (KafkaConsumer<String, String> consumer = new KafkaConsumer<>(props)) {
      consumer.subscribe(Collections.singletonList("heatcheck.flags.v1.dlt"));
      long deadline = System.currentTimeMillis() + 15_000;
      while (System.currentTimeMillis() < deadline && (!sawPoison || !sawV2)) {
        ConsumerRecords<String, String> records = consumer.poll(Duration.ofMillis(300));
        for (ConsumerRecord<String, String> rec : records) {
          dltFound++;
          if (poisonPill.equals(rec.value())) {
            sawPoison = true;
          }
          if (rec.value() != null && rec.value().contains("\"schema_version\": \"2.0\"")) {
            sawV2 = true;
          }
        }
      }
    }
    assertTrue(sawPoison, "Poison pill should have been routed to heatcheck.flags.v1.dlt");
    assertTrue(sawV2, "Unknown major schema_version 2.0 should have been routed to DLT");
    assertTrue(dltFound >= 2);
  }

  @Test
  void routesMissingParentToDltWithReasonHeaderAfterRetriesExhausted() throws Exception {
    String eventId = UUID.randomUUID().toString();
    String orphanEvent =
        """
        {
          "schema_version": "1.0",
          "event_id": "%s",
          "family_id": "0777999",
          "week_start": "2020-05-25",
          "raw_score": 0.61,
          "calibrated_prob": 0.38,
          "rank": 9,
          "model_version": "lgbm-oof-sigmoid-v2",
          "top_reasons": []
        }
        """
            .formatted(eventId);

    kafkaTemplate.send("heatcheck.flags.v1", "0777999", orphanEvent).get(10, TimeUnit.SECONDS);

    Map<String, Object> props =
        Map.of(
            ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG,
            redpanda.getBootstrapServers(),
            ConsumerConfig.GROUP_ID_CONFIG,
            "dlt-missing-parent-" + UUID.randomUUID(),
            ConsumerConfig.AUTO_OFFSET_RESET_CONFIG,
            "earliest",
            ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class,
            ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class);

    String observedReason = null;
    try (KafkaConsumer<String, String> consumer = new KafkaConsumer<>(props)) {
      consumer.subscribe(Collections.singletonList("heatcheck.flags.v1.dlt"));
      long deadline = System.currentTimeMillis() + 20_000;
      while (System.currentTimeMillis() < deadline && observedReason == null) {
        ConsumerRecords<String, String> records = consumer.poll(Duration.ofMillis(300));
        for (ConsumerRecord<String, String> rec : records) {
          if (rec.value() != null && rec.value().contains(eventId)) {
            var hdr = rec.headers().lastHeader(KafkaConfig.DLT_REASON_HEADER);
            if (hdr != null) {
              observedReason = new String(hdr.value(), StandardCharsets.UTF_8);
            }
          }
        }
      }
    }
    assertEquals(
        "MISSING_PARENT_SCORE",
        observedReason,
        "Exhausted missing-parent event must land on DLT with x-heatcheck-dlt-reason=MISSING_PARENT_SCORE");
  }

  @Test
  void publishesOpenApiContractAtApiDocsEndpoint() throws Exception {
    String openApiJson = restTemplate.getForObject("/v3/api-docs", String.class);
    assertNotNull(openApiJson);
    assertTrue(openApiJson.contains("/v1/families"));
    assertTrue(openApiJson.contains("/v1/simulations"));
    assertTrue(openApiJson.contains("/v1/admin/scoring-runs/import"));
    assertTrue(openApiJson.contains("/v1/admin/scoring-runs/{week}/reconciliation"));

    // Write openapi.json when requested via -DexportOpenApi=true; otherwise fail CI on drift.
    // Remove ephemeral random test port under "servers" so spec is deterministic across runs.
    Path committedSpec = Path.of("..", "openapi.json");
    ObjectMapper mapper = new ObjectMapper();
    ObjectNode liveNode = (ObjectNode) mapper.readTree(openApiJson);
    liveNode.remove("servers");
    if (Boolean.parseBoolean(System.getProperty("exportOpenApi", "false"))) {
      Files.writeString(
          committedSpec,
          mapper.writerWithDefaultPrettyPrinter().writeValueAsString(liveNode) + "\n",
          StandardCharsets.UTF_8);
    } else {
      assertTrue(Files.exists(committedSpec), "Committed core-api/openapi.json must exist");
      ObjectNode committedNode = (ObjectNode) mapper.readTree(Files.readString(committedSpec));
      committedNode.remove("servers");
      assertEquals(
          committedNode,
          liveNode,
          "core-api/openapi.json drifted from live /v3/api-docs. Re-export with -DexportOpenApi=true");
    }
  }

  private UUID awaitFlagId(String familyId, LocalDate week, String modelVersion) throws Exception {
    long deadline = System.currentTimeMillis() + 15_000;
    while (System.currentTimeMillis() < deadline) {
      List<UUID> ids =
          jdbc.query(
              "SELECT id FROM flags WHERE family_id = ? AND week_start = ? AND model_version = ?",
              (rs, i) -> rs.getObject("id", UUID.class),
              familyId,
              java.sql.Date.valueOf(week),
              modelVersion);
      if (!ids.isEmpty()) {
        return ids.getFirst();
      }
      Thread.sleep(150);
    }
    return null;
  }
}
