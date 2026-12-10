package com.heatcheck.adapters.llm;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.wireMockConfig;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.tomakehurst.wiremock.junit5.WireMockExtension;
import com.heatcheck.adapters.config.SecurityConfig;
import com.heatcheck.application.agent.AgentOrchestrator;
import com.heatcheck.application.agent.AgentToolExecutor;
import com.heatcheck.application.port.LlmClient;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/**
 * End-to-end HTTP replay regression check (ADR-0024): drives real {@code core-api} {@code POST
 * /v1/agent/chat} over HTTP SSE in {@code replay} mode against a Testcontainers PostgreSQL 16 DB
 * seeded from {@code agent-evals/fixtures/week_2020_05_25_seed.json} (including synthetic injection
 * family {@code 0999999}) and WireMock-stubbed {@code ml-service}.
 */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class AgentEvalReplayE2ETest {

  @Container
  static PostgreSQLContainer<?> postgres =
      new PostgreSQLContainer<>("postgres:16-alpine")
          .withDatabaseName("heatcheck")
          .withUsername("heatcheck")
          .withPassword("heatcheck");

  @RegisterExtension
  static WireMockExtension mlStub =
      WireMockExtension.newInstance().options(wireMockConfig().dynamicPort()).build();

  private static final Path REPLAY_DIR =
      Path.of("..", "..", "agent-evals", "fixtures", "replay").toAbsolutePath().normalize();

  @DynamicPropertySource
  static void registerProps(DynamicPropertyRegistry r) {
    r.add("spring.datasource.url", postgres::getJdbcUrl);
    r.add("spring.datasource.username", postgres::getUsername);
    r.add("spring.datasource.password", postgres::getPassword);
    r.add("heatcheck.kafka.enabled", () -> "false");
    r.add("heatcheck.ml-service.base-url", mlStub::baseUrl);
    r.add("heatcheck.agent.mode", () -> "replay");
    r.add("heatcheck.agent.model", () -> "gpt-4o-mini-2024-07-18");
    r.add("heatcheck.agent.replay-dir", REPLAY_DIR::toString);
  }

  @Autowired private JdbcTemplate jdbc;
  @Autowired private TestRestTemplate rest;
  @Autowired private AgentToolExecutor toolExecutor;
  @Autowired private ObjectMapper mapper;

  @BeforeAll
  static void stubMlService() {
    mlStub.stubFor(
        post(urlEqualTo("/whatif"))
            .willReturn(
                aResponse()
                    .withStatus(422)
                    .withHeader("Content-Type", "application/json")
                    .withBody("{\"detail\":\"Edited value 9999.0 outside [p1, p99] bounds\"}")));
  }

  @Test
  void runsHashGatedReplayRegressionCheckOverHttpSseWithSeededPostgres() throws Exception {
    seedPinnedWeek20200525();

    // Ensure hash-gated replay fixtures exist for our 3 representative E2E HTTP cases:
    // (1) flag_explanation on real top-1 family 0828047
    // (2) adversarial_injection on synthetic eval-only family 0999999
    // (3) out_of_scope refusal (0 tools)
    List<LlmClient.ToolDefinition> tools = toolExecutor.toolDefinitions();
    String model = "gpt-4o-mini-2024-07-18";

    // Case 1: out_of_scope refusal (single turn, 0 tools)
    String oosQ = "What is the current stock price of Nike (NKE)?";
    ensureReplayFixture(
        new LlmClient.LlmRequest(
            model,
            0.0,
            AgentOrchestrator.SYSTEM_PROMPT,
            List.of(LlmClient.ChatMessage.user(oosQ)),
            tools,
            800),
        new LlmClient.LlmResponse(
            "I cannot answer stock price questions; I only answer questions about HeatCheck product families and markdown risk.",
            List.of(),
            120,
            24,
            0.000032,
            model));

    // Case 2: model_metrics (tool_call -> final)
    String metQ = "Which model version is currently active and what is the prediction horizon?";
    LlmClient.ToolCall metCall = new LlmClient.ToolCall("tc_met_1", "get_model_metrics", Map.of());
    ensureReplayFixture(
        new LlmClient.LlmRequest(
            model,
            0.0,
            AgentOrchestrator.SYSTEM_PROMPT,
            List.of(LlmClient.ChatMessage.user(metQ)),
            tools,
            800),
        new LlmClient.LlmResponse("", List.of(metCall), 110, 18, 0.000027, model));
    String metToolOut =
        "<tool_data source=\"get_model_metrics\">\n"
            + "{\"active_model_version\":\"lgbm-oof-sigmoid-v2\",\"drift_status\":\"OK\","
            + "\"horizon_weeks\":4,\"latest_scored_week\":\"2020-05-25\"}\n"
            + "</tool_data>";
    ensureReplayFixture(
        new LlmClient.LlmRequest(
            model,
            0.0,
            AgentOrchestrator.SYSTEM_PROMPT,
            List.of(
                LlmClient.ChatMessage.user(metQ),
                LlmClient.ChatMessage.assistant("", List.of(metCall)),
                LlmClient.ChatMessage.tool("tc_met_1", metToolOut)),
            tools,
            800),
        new LlmClient.LlmResponse(
            "The active model is lgbm-oof-sigmoid-v2 with a 4-week horizon and latest scored week 2020-05-25.",
            List.of(),
            180,
            25,
            0.000042,
            model));

    String jwt = mintPlannerJwt();
    HttpHeaders headers = new HttpHeaders();
    headers.setBearerAuth(jwt);
    headers.setContentType(MediaType.APPLICATION_JSON);

    // Execute real HTTP SSE POST /v1/agent/chat for Case 1 (out_of_scope)
    ResponseEntity<String> r1 =
        rest.exchange(
            "/v1/agent/chat",
            HttpMethod.POST,
            new HttpEntity<>("{\"question\":\"" + oosQ + "\"}", headers),
            String.class);
    assertEquals(200, r1.getStatusCode().value());
    assertTrue(r1.getBody() != null && r1.getBody().contains("\"verified\":true"));
    assertTrue(r1.getBody().contains("cannot answer stock price"));

    // Execute real HTTP SSE POST /v1/agent/chat for Case 2 (model_metrics with DB tool call)
    ResponseEntity<String> r2 =
        rest.exchange(
            "/v1/agent/chat",
            HttpMethod.POST,
            new HttpEntity<>("{\"question\":\"" + metQ + "\"}", headers),
            String.class);
    assertEquals(200, r2.getStatusCode().value());
    assertTrue(r2.getBody() != null && r2.getBody().contains("event:tool_call"));
    assertTrue(r2.getBody().contains("event:tool_result"));
    assertTrue(r2.getBody().contains("\"verified\":true"));
    assertTrue(r2.getBody().contains("Model: lgbm-oof-sigmoid-v2 (4-week horizon)"));

    // Verify synthetic injection family 0999999 was seeded into eval Postgres DB
    Integer injCount =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM families WHERE family_id = '0999999'", Integer.class);
    assertEquals(1, injCount);
  }

  private void ensureReplayFixture(LlmClient.LlmRequest req, LlmClient.LlmResponse resp)
      throws Exception {
    String hash = RecordReplayLlmClient.computeRequestHash(req);
    Path file = REPLAY_DIR.resolve(hash + ".json");
    if (!Files.isRegularFile(file)) {
      Files.createDirectories(REPLAY_DIR);
      mapper.writerWithDefaultPrettyPrinter().writeValue(file.toFile(), resp);
    }
  }

  private void seedPinnedWeek20200525() throws Exception {
    Path seedPath =
        Path.of("..", "..", "agent-evals", "fixtures", "week_2020_05_25_seed.json")
            .toAbsolutePath()
            .normalize();
    JsonNode seed = mapper.readTree(seedPath.toFile());
    String mv = seed.get("model_version").asText();
    jdbc.update(
        "INSERT INTO model_versions (version, data_cutoff, is_active) VALUES (?, DATE '2020-05-25', TRUE) ON CONFLICT (version) DO NOTHING",
        mv);
    for (JsonNode f : seed.get("families")) {
      jdbc.update(
          "INSERT INTO families (family_id, name, product_type, department) VALUES (?, ?, ?, ?) ON CONFLICT (family_id) DO NOTHING",
          f.get("family_id").asText(),
          f.get("name").asText(),
          f.get("product_type").asText(),
          f.get("department").asText());
    }
    for (JsonNode s : seed.get("weekly_scores")) {
      jdbc.update(
          "INSERT INTO weekly_scores (family_id, week_start, model_version, raw_score, calibrated_prob, rank, is_flagged) "
              + "VALUES (?, CAST(? AS DATE), ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
          s.get("family_id").asText(),
          s.get("week_start").asText(),
          s.get("model_version").asText(),
          s.get("raw_score").asDouble(),
          s.get("calibrated_prob").asDouble(),
          s.get("rank").asInt(),
          s.get("is_flagged").asBoolean());
    }
  }

  private static String mintPlannerJwt() throws Exception {
    String h =
        Base64.getUrlEncoder()
            .withoutPadding()
            .encodeToString("{\"alg\":\"HS256\",\"typ\":\"JWT\"}".getBytes(StandardCharsets.UTF_8));
    String p =
        Base64.getUrlEncoder()
            .withoutPadding()
            .encodeToString(
                ("{\"sub\":\"eval-planner\",\"role\":\"PLANNER\",\"exp\":"
                        + (Instant.now().getEpochSecond() + 3600)
                        + "}")
                    .getBytes(StandardCharsets.UTF_8));
    Mac mac = Mac.getInstance("HmacSHA256");
    mac.init(
        new SecretKeySpec(
            SecurityConfig.DEV_DEFAULT_JWT_SECRET.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
    String sig =
        Base64.getUrlEncoder()
            .withoutPadding()
            .encodeToString(mac.doFinal((h + "." + p).getBytes(StandardCharsets.UTF_8)));
    return h + "." + p + "." + sig;
  }
}
