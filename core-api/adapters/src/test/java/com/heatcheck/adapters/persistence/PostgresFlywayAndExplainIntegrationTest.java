package com.heatcheck.adapters.persistence;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.domain.ModelVersion;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.WeeklyRiskScore;
import java.io.BufferedReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

@Testcontainers
class PostgresFlywayAndExplainIntegrationTest {

  @Container
  static PostgreSQLContainer<?> postgres =
      new PostgreSQLContainer<>("postgres:16-alpine")
          .withDatabaseName("heatcheck")
          .withUsername("heatcheck")
          .withPassword("heatcheck");

  private static JdbcTemplate jdbc;
  private static JdbcScoreStoreAdapter store;

  @BeforeAll
  static void migrateAndInit() {
    DriverManagerDataSource ds = new DriverManagerDataSource();
    ds.setDriverClassName("org.postgresql.Driver");
    ds.setUrl(postgres.getJdbcUrl());
    ds.setUsername(postgres.getUsername());
    ds.setPassword(postgres.getPassword());

    Flyway.configure().dataSource(ds).locations("classpath:db/migration").load().migrate();
    jdbc = new JdbcTemplate(ds);
    store = new JdbcScoreStoreAdapter(jdbc, new NamedParameterJdbcTemplate(ds));
  }

  @Test
  void defaultPartitionAcceptsUnlistedWeekAndDemonstratesTrapAndSplitProcedure() {
    store.upsertModelVersion(
        new ModelVersion("lgbm-oof-sigmoid-v2", LocalDate.of(2020, 5, 25), true, Instant.now()));
    LocalDate futureWeek = LocalDate.of(2025, 1, 6);
    store.batchUpsertWeeklyScores(
        List.of(
            new WeeklyRiskScore(
                new ProductFamilyId("9999001"),
                futureWeek,
                0.81,
                0.42,
                1,
                true,
                "lgbm-oof-sigmoid-v2")));

    // Verify row landed in weekly_scores_default
    Integer defaultCount =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM weekly_scores_default WHERE family_id = '9999001'",
            Integer.class);
    assertEquals(1, defaultCount);

    // Default-partition trap (ADR-0018): attaching a 2025 partition fails while default holds 2025
    // rows
    assertThrows(
        DataIntegrityViolationException.class,
        () ->
            jdbc.execute(
                "CREATE TABLE weekly_scores_2025 PARTITION OF weekly_scores "
                    + "FOR VALUES FROM ('2025-01-01') TO ('2026-01-01')"));

    // 4-step split procedure from ADR-0018 (regular staging table so it survives across
    // connections)
    jdbc.execute("DROP TABLE IF EXISTS tmp_split_2025");
    jdbc.execute(
        "CREATE TABLE tmp_split_2025 AS SELECT * FROM weekly_scores_default "
            + "WHERE week_start >= '2025-01-01' AND week_start < '2026-01-01'");
    jdbc.execute(
        "DELETE FROM weekly_scores_default "
            + "WHERE week_start >= '2025-01-01' AND week_start < '2026-01-01'");
    jdbc.execute(
        "CREATE TABLE weekly_scores_2025 PARTITION OF weekly_scores "
            + "FOR VALUES FROM ('2025-01-01') TO ('2026-01-01')");
    jdbc.execute("INSERT INTO weekly_scores SELECT * FROM tmp_split_2025");
    jdbc.execute("DROP TABLE tmp_split_2025");

    Integer newPartCount =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM weekly_scores_2025 WHERE family_id = '9999001'", Integer.class);
    Integer remainingDefault =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM weekly_scores_default WHERE family_id = '9999001'",
            Integer.class);
    assertEquals(1, newPartCount);
    assertEquals(0, remainingDefault);
  }

  @Test
  void duplicateImportIsIdempotentAndReconciliationDetectsMissingFlags() {
    store.upsertModelVersion(
        new ModelVersion("lgbm-oof-sigmoid-v2", LocalDate.of(2020, 5, 25), true, Instant.now()));
    LocalDate week = LocalDate.of(2020, 4, 6);
    List<WeeklyRiskScore> batch =
        List.of(
            new WeeklyRiskScore(
                new ProductFamilyId("8888001"), week, 0.90, 0.55, 1, true, "lgbm-oof-sigmoid-v2"),
            new WeeklyRiskScore(
                new ProductFamilyId("8888002"), week, 0.20, 0.08, 2, false, "lgbm-oof-sigmoid-v2"));

    store.batchUpsertWeeklyScores(batch);
    store.batchUpsertWeeklyScores(batch);

    Integer rowCount =
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM weekly_scores WHERE week_start = ?",
            Integer.class,
            java.sql.Date.valueOf(week));
    assertEquals(2, rowCount);

    // Flagged row 8888001 has no row in flags yet -> reconciliation detects it
    List<ScoreStorePort.UnreconciledFlag> missing = store.findUnreconciledFlags(week);
    assertEquals(1, missing.size());
    assertEquals("8888001", missing.getFirst().familyId().value());

    // After flag event is processed -> reconciliation returns 0
    store.upsertFlagFromEvent(
        UUID.randomUUID(),
        new ProductFamilyId("8888001"),
        week,
        "lgbm-oof-sigmoid-v2",
        List.of(),
        Instant.now());
    assertTrue(store.findUnreconciledFlags(week).isEmpty());
  }

  @Test
  void backfillRealWeeksAndRecordExplainAnalyzeWithAndWithoutCompositeIndex() throws Exception {
    store.upsertModelVersion(
        new ModelVersion("lgbm-oof-sigmoid-v2", LocalDate.of(2020, 5, 25), true, Instant.now()));

    List<String> weeks =
        List.of("2020-04-20", "2020-04-27", "2020-05-04", "2020-05-11", "2020-05-18", "2020-05-25");
    Path repoScoresDir = Path.of("..", "..", "data", "scores");
    ObjectMapper mapper = new ObjectMapper();
    int totalLoaded = 0;

    for (String w : weeks) {
      Path ndjson = repoScoresDir.resolve("week=" + w).resolve("scores.ndjson");
      if (Files.exists(ndjson)) {
        List<WeeklyRiskScore> weekRows = new ArrayList<>();
        try (BufferedReader br = Files.newBufferedReader(ndjson)) {
          String line;
          while ((line = br.readLine()) != null) {
            if (line.isBlank()) {
              continue;
            }
            JsonNode n = mapper.readTree(line);
            weekRows.add(
                new WeeklyRiskScore(
                    new ProductFamilyId(n.get("family_id").asText()),
                    LocalDate.parse(n.get("week_start").asText()),
                    n.get("raw_score").asDouble(),
                    n.get("calibrated_prob").asDouble(),
                    n.get("rank").asInt(),
                    n.get("is_flagged").asBoolean(),
                    n.get("model_version").asText()));
          }
        }
        totalLoaded += store.batchUpsertWeeklyScores(weekRows);
      }
    }

    // Fallback for CI where gitignored data/ is not checked out
    if (totalLoaded == 0) {
      for (String w : weeks) {
        LocalDate weekDate = LocalDate.parse(w);
        List<WeeklyRiskScore> synth = new ArrayList<>();
        for (int r = 1; r <= 3500; r++) {
          double prob = Math.max(0.01, 0.95 - (r / 4000.0));
          double rawScore = Math.min(1.0, Math.max(0.0, prob * 0.95));
          synth.add(
              new WeeklyRiskScore(
                  new ProductFamilyId(String.format("%07d", r)),
                  weekDate,
                  rawScore,
                  prob,
                  r,
                  r <= 50,
                  "lgbm-oof-sigmoid-v2"));
        }
        totalLoaded += store.batchUpsertWeeklyScores(synth);
      }
    }
    assertTrue(totalLoaded >= 20_000, "Expected >= 20,000 backfilled rows, got " + totalLoaded);

    jdbc.execute("ANALYZE weekly_scores");
    jdbc.execute("ANALYZE families");
    jdbc.execute("ANALYZE flags");

    String explainSql =
        """
        EXPLAIN (ANALYZE, BUFFERS)
        SELECT ws.family_id, f.name, f.product_type, ws.week_start, ws.raw_score,
               ws.calibrated_prob, ws.rank, ws.is_flagged, ws.model_version,
               fl.status AS flag_status, fl.id AS flag_id
        FROM weekly_scores ws
        INNER JOIN families f ON f.family_id = ws.family_id
        LEFT JOIN flags fl
          ON fl.family_id = ws.family_id
         AND fl.week_start = ws.week_start
         AND fl.model_version = ws.model_version
        WHERE ws.week_start = DATE '2020-05-25'
          AND ws.model_version = 'lgbm-oof-sigmoid-v2'
          AND ws.calibrated_prob >= 0.15
        ORDER BY ws.rank ASC
        LIMIT 50 OFFSET 0
        """;

    List<String> planWithIndex = jdbc.query(explainSql, (rs, i) -> rs.getString(1));
    String joinedWith = String.join("\n", planWithIndex);
    System.out.println(
        "=== EXPLAIN ANALYZE WITH idx_weekly_scores_watchlist (rows=" + totalLoaded + ") ===");
    System.out.println(joinedWith);
    assertTrue(
        (joinedWith.contains("Index Only Scan") || joinedWith.contains("Index Scan"))
            && joinedWith.contains("week_start_model_version_rank"),
        "Expected Index Scan / Index Only Scan on partitioned watchlist covering index:\n"
            + joinedWith);

    // Drop index and re-measure
    jdbc.execute("DROP INDEX idx_weekly_scores_watchlist");
    jdbc.execute("ANALYZE weekly_scores");

    List<String> planWithoutIndex = jdbc.query(explainSql, (rs, i) -> rs.getString(1));
    String joinedWithout = String.join("\n", planWithoutIndex);
    System.out.println(
        "=== EXPLAIN ANALYZE WITHOUT idx_weekly_scores_watchlist (rows=" + totalLoaded + ") ===");
    System.out.println(joinedWithout);
    assertFalse(joinedWithout.contains("week_start_model_version_rank"));

    // Restore index
    jdbc.execute(
        "CREATE INDEX idx_weekly_scores_watchlist "
            + "ON weekly_scores (week_start, model_version, rank) "
            + "INCLUDE (family_id, raw_score, calibrated_prob, is_flagged)");
  }
}
