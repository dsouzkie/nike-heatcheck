package com.heatcheck.adapters.persistence;

import com.heatcheck.application.port.ScoreStorePort;
import com.heatcheck.domain.Flag;
import com.heatcheck.domain.FlagStatus;
import com.heatcheck.domain.ModelVersion;
import com.heatcheck.domain.ProductFamily;
import com.heatcheck.domain.ProductFamilyId;
import com.heatcheck.domain.Reason;
import com.heatcheck.domain.Simulation;
import com.heatcheck.domain.WeeklyRiskScore;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class JdbcScoreStoreAdapter implements ScoreStorePort {

  private final JdbcTemplate jdbc;
  private final NamedParameterJdbcTemplate namedJdbc;

  public JdbcScoreStoreAdapter(JdbcTemplate jdbc, NamedParameterJdbcTemplate namedJdbc) {
    this.jdbc = jdbc;
    this.namedJdbc = namedJdbc;
  }

  @Override
  public Optional<LocalDate> findLatestScoredWeek() {
    List<LocalDate> rows =
        jdbc.query(
            "SELECT MAX(week_start) FROM weekly_scores",
            (rs, i) -> {
              Date d = rs.getDate(1);
              return d != null ? d.toLocalDate() : null;
            });
    return rows.isEmpty() ? Optional.empty() : Optional.ofNullable(rows.getFirst());
  }

  @Override
  public Optional<String> findActiveModelVersion() {
    List<String> rows =
        jdbc.query(
            "SELECT version FROM model_versions WHERE is_active = TRUE ORDER BY created_at DESC LIMIT 1",
            (rs, i) -> rs.getString(1));
    return rows.stream().findFirst();
  }

  @Override
  public List<WatchlistRow> queryWatchlist(
      LocalDate weekStart, String modelVersion, double minRisk, int page, int size) {
    String sql =
        """
        SELECT ws.family_id, f.name, f.product_type, ws.week_start, ws.raw_score,
               ws.calibrated_prob, ws.rank, ws.is_flagged, ws.model_version,
               fl.status AS flag_status, fl.id AS flag_id
        FROM weekly_scores ws
        INNER JOIN families f ON f.family_id = ws.family_id
        LEFT JOIN flags fl
          ON fl.family_id = ws.family_id
         AND fl.week_start = ws.week_start
         AND fl.model_version = ws.model_version
        WHERE ws.week_start = :weekStart
          AND ws.model_version = :modelVersion
          AND ws.calibrated_prob >= :minRisk
        ORDER BY ws.rank ASC
        LIMIT :limit OFFSET :offset
        """;
    Map<String, Object> params =
        Map.of(
            "weekStart",
            Date.valueOf(weekStart),
            "modelVersion",
            modelVersion,
            "minRisk",
            minRisk,
            "limit",
            size,
            "offset",
            page * size);
    return namedJdbc.query(
        sql,
        params,
        (rs, i) ->
            new WatchlistRow(
                new ProductFamilyId(rs.getString("family_id")),
                rs.getString("name"),
                rs.getString("product_type"),
                rs.getDate("week_start").toLocalDate(),
                rs.getDouble("raw_score"),
                rs.getDouble("calibrated_prob"),
                rs.getInt("rank"),
                rs.getBoolean("is_flagged"),
                rs.getString("model_version"),
                rs.getString("flag_status"),
                rs.getObject("flag_id", UUID.class)));
  }

  @Override
  public long countWatchlist(LocalDate weekStart, String modelVersion, double minRisk) {
    Long cnt =
        namedJdbc.queryForObject(
            """
            SELECT COUNT(*)
            FROM weekly_scores
            WHERE week_start = :weekStart
              AND model_version = :modelVersion
              AND calibrated_prob >= :minRisk
            """,
            Map.of(
                "weekStart",
                Date.valueOf(weekStart),
                "modelVersion",
                modelVersion,
                "minRisk",
                minRisk),
            Long.class);
    return cnt != null ? cnt : 0L;
  }

  @Override
  public Optional<ProductFamily> findFamily(ProductFamilyId familyId) {
    List<ProductFamily> rows =
        jdbc.query(
            "SELECT family_id, name, product_type, department FROM families WHERE family_id = ?",
            (rs, i) ->
                new ProductFamily(
                    new ProductFamilyId(rs.getString("family_id")),
                    rs.getString("name"),
                    rs.getString("product_type"),
                    rs.getString("department")),
            familyId.value());
    return rows.stream().findFirst();
  }

  @Override
  public List<WeeklyRiskScore> findFamilyTimeline(ProductFamilyId familyId) {
    return jdbc.query(
        """
        SELECT family_id, week_start, raw_score, calibrated_prob, rank, is_flagged, model_version
        FROM weekly_scores
        WHERE family_id = ?
        ORDER BY week_start DESC
        """,
        (rs, i) ->
            new WeeklyRiskScore(
                new ProductFamilyId(rs.getString("family_id")),
                rs.getDate("week_start").toLocalDate(),
                rs.getDouble("raw_score"),
                rs.getDouble("calibrated_prob"),
                rs.getInt("rank"),
                rs.getBoolean("is_flagged"),
                rs.getString("model_version")),
        familyId.value());
  }

  @Override
  public List<Reason> findStoredReasons(
      ProductFamilyId familyId, LocalDate weekStart, String modelVersion) {
    return jdbc.query(
        """
        SELECT feature, feature_value, contribution, unit, direction, text
        FROM reasons
        WHERE family_id = ? AND week_start = ? AND model_version = ?
        ORDER BY rank_order ASC
        """,
        (rs, i) ->
            new Reason(
                rs.getString("feature"),
                (Double) rs.getObject("feature_value"),
                rs.getDouble("contribution"),
                rs.getString("unit"),
                rs.getString("direction"),
                rs.getString("text")),
        familyId.value(),
        Date.valueOf(weekStart),
        modelVersion);
  }

  @Override
  public Optional<Flag> findFlagById(UUID flagId) {
    List<Flag> rows =
        jdbc.query(
            """
            SELECT id, event_id, family_id, week_start, model_version, status,
                   disposition_note, updated_by, updated_at
            FROM flags
            WHERE id = ?
            """,
            (rs, i) ->
                new Flag(
                    rs.getObject("id", UUID.class),
                    rs.getObject("event_id", UUID.class),
                    new ProductFamilyId(rs.getString("family_id")),
                    rs.getDate("week_start").toLocalDate(),
                    rs.getString("model_version"),
                    FlagStatus.valueOf(rs.getString("status")),
                    rs.getString("disposition_note"),
                    rs.getString("updated_by"),
                    rs.getTimestamp("updated_at").toInstant()),
            flagId);
    return rows.stream().findFirst();
  }

  @Override
  @Transactional
  public void saveFlag(Flag flag, String actor, String action, String detail) {
    jdbc.update(
        """
        INSERT INTO flags (id, event_id, family_id, week_start, model_version, status,
                           disposition_note, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
          status = EXCLUDED.status,
          disposition_note = EXCLUDED.disposition_note,
          updated_by = EXCLUDED.updated_by,
          updated_at = EXCLUDED.updated_at
        """,
        flag.id(),
        flag.eventId(),
        flag.familyId().value(),
        Date.valueOf(flag.weekStart()),
        flag.modelVersion(),
        flag.status().name(),
        flag.dispositionNote(),
        flag.updatedBy(),
        Timestamp.from(flag.updatedAt()));

    jdbc.update(
        "INSERT INTO audit_log (entity_type, entity_id, action, actor, detail) VALUES (?, ?, ?, ?, ?)",
        "FLAG",
        flag.id().toString(),
        action,
        actor,
        detail);
  }

  @Override
  public Optional<Simulation> findSimulationByIdempotencyKey(String idempotencyKey) {
    List<Simulation> rows =
        jdbc.query(
            """
            SELECT id, idempotency_key, request_hash, family_id, week_start,
                   baseline_raw_score, baseline_calibrated_prob,
                   counterfactual_raw_score, counterfactual_calibrated_prob,
                   model_version, response_json, created_at
            FROM simulations
            WHERE idempotency_key = ?
            """,
            (rs, i) ->
                new Simulation(
                    rs.getObject("id", UUID.class),
                    rs.getString("idempotency_key"),
                    rs.getString("request_hash"),
                    new ProductFamilyId(rs.getString("family_id")),
                    rs.getDate("week_start").toLocalDate(),
                    rs.getDouble("baseline_raw_score"),
                    rs.getDouble("baseline_calibrated_prob"),
                    rs.getDouble("counterfactual_raw_score"),
                    rs.getDouble("counterfactual_calibrated_prob"),
                    rs.getString("model_version"),
                    rs.getString("response_json"),
                    rs.getTimestamp("created_at").toInstant()),
            idempotencyKey);
    return rows.stream().findFirst();
  }

  @Override
  @Transactional
  public void saveSimulation(Simulation sim) {
    jdbc.update(
        """
        INSERT INTO simulations (
            id, idempotency_key, request_hash, family_id, week_start,
            baseline_raw_score, baseline_calibrated_prob,
            counterfactual_raw_score, counterfactual_calibrated_prob,
            model_version, response_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        sim.id(),
        sim.idempotencyKey(),
        sim.requestHash(),
        sim.familyId().value(),
        Date.valueOf(sim.weekStart()),
        sim.baselineRawScore(),
        sim.baselineCalibratedProb(),
        sim.counterfactualRawScore(),
        sim.counterfactualCalibratedProb(),
        sim.modelVersion(),
        sim.responseJson(),
        Timestamp.from(sim.createdAt()));
  }

  @Override
  @Transactional
  public void upsertModelVersion(ModelVersion mv) {
    if (mv.active()) {
      jdbc.update("UPDATE model_versions SET is_active = FALSE WHERE is_active = TRUE");
    }
    jdbc.update(
        """
        INSERT INTO model_versions (version, data_cutoff, is_active, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (version) DO UPDATE SET
          data_cutoff = EXCLUDED.data_cutoff,
          is_active = EXCLUDED.is_active
        """,
        mv.version(),
        mv.dataCutoff() != null ? Date.valueOf(mv.dataCutoff()) : null,
        mv.active(),
        Timestamp.from(mv.createdAt()));
  }

  @Override
  @Transactional
  public int batchUpsertWeeklyScores(List<WeeklyRiskScore> scores) {
    // Ensure parent families exist before upserting weekly_scores
    jdbc.batchUpdate(
        """
        INSERT INTO families (family_id, name)
        VALUES (?, ?)
        ON CONFLICT (family_id) DO NOTHING
        """,
        scores,
        500,
        (ps, s) -> {
          ps.setString(1, s.familyId().value());
          ps.setString(2, "Family " + s.familyId().value());
        });

    jdbc.batchUpdate(
        """
        INSERT INTO weekly_scores (
            family_id, week_start, model_version, raw_score, calibrated_prob, rank, is_flagged)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (family_id, week_start, model_version) DO UPDATE SET
          raw_score = EXCLUDED.raw_score,
          calibrated_prob = EXCLUDED.calibrated_prob,
          rank = EXCLUDED.rank,
          is_flagged = EXCLUDED.is_flagged
        """,
        scores,
        500,
        (ps, s) -> {
          ps.setString(1, s.familyId().value());
          ps.setDate(2, Date.valueOf(s.weekStart()));
          ps.setString(3, s.modelVersion());
          ps.setDouble(4, s.rawScore());
          ps.setDouble(5, s.calibratedProb());
          ps.setInt(6, s.rank());
          ps.setBoolean(7, s.isFlagged());
        });
    return scores.size();
  }

  @Override
  public List<UnreconciledFlag> findUnreconciledFlags(LocalDate weekStart) {
    return jdbc.query(
        """
        SELECT ws.family_id, ws.week_start, ws.model_version, ws.rank
        FROM weekly_scores ws
        LEFT JOIN flags f
          ON f.family_id = ws.family_id
         AND f.week_start = ws.week_start
         AND f.model_version = ws.model_version
        WHERE ws.week_start = ?
          AND ws.is_flagged = TRUE
          AND f.id IS NULL
        ORDER BY ws.rank ASC
        """,
        (rs, i) ->
            new UnreconciledFlag(
                new ProductFamilyId(rs.getString("family_id")),
                rs.getDate("week_start").toLocalDate(),
                rs.getString("model_version"),
                rs.getInt("rank")),
        Date.valueOf(weekStart));
  }

  @Override
  public boolean weeklyScoreExists(
      ProductFamilyId familyId, LocalDate weekStart, String modelVersion) {
    Integer cnt =
        jdbc.queryForObject(
            """
            SELECT COUNT(*)
            FROM weekly_scores
            WHERE family_id = ? AND week_start = ? AND model_version = ?
            """,
            Integer.class,
            familyId.value(),
            Date.valueOf(weekStart),
            modelVersion);
    return cnt != null && cnt > 0;
  }

  @Override
  @Transactional
  public void upsertFlagFromEvent(
      UUID eventId,
      ProductFamilyId familyId,
      LocalDate weekStart,
      String modelVersion,
      List<Reason> reasons,
      Instant processedAt) {
    // Carry forward any existing non-NEW disposition for the same (family_id, week_start) across
    // model reruns (ADR-0017), and never reset ACKNOWLEDGED/DISMISSED/RESOLVED back to NEW.
    List<String> existingStatuses =
        jdbc.query(
            """
            SELECT status FROM flags
            WHERE family_id = ? AND week_start = ? AND status <> 'NEW'
            ORDER BY updated_at DESC LIMIT 1
            """,
            (rs, i) -> rs.getString("status"),
            familyId.value(),
            Date.valueOf(weekStart));
    String initialStatus =
        existingStatuses.isEmpty() ? FlagStatus.NEW.name() : existingStatuses.getFirst();

    UUID flagId = UUID.randomUUID();
    int inserted =
        jdbc.update(
            """
            INSERT INTO flags (
                id, event_id, family_id, week_start, model_version, status, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'flag-consumer', ?)
            ON CONFLICT (family_id, week_start, model_version) DO NOTHING
            """,
            flagId,
            eventId,
            familyId.value(),
            Date.valueOf(weekStart),
            modelVersion,
            initialStatus,
            Timestamp.from(processedAt));

    if (inserted > 0) {
      jdbc.update(
          "INSERT INTO audit_log (entity_type, entity_id, action, actor, detail) VALUES (?, ?, ?, ?, ?)",
          "FLAG",
          flagId.toString(),
          "FLAG_RAISED",
          "flag-consumer",
          "event_id=" + eventId + ", model_version=" + modelVersion);
    }

    if (reasons != null && !reasons.isEmpty()) {
      for (int i = 0; i < reasons.size(); i++) {
        Reason r = reasons.get(i);
        jdbc.update(
            """
            INSERT INTO reasons (
                family_id, week_start, model_version, rank_order,
                feature, feature_value, contribution, unit, direction, text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (family_id, week_start, model_version, rank_order) DO UPDATE SET
              feature = EXCLUDED.feature,
              feature_value = EXCLUDED.feature_value,
              contribution = EXCLUDED.contribution,
              unit = EXCLUDED.unit,
              direction = EXCLUDED.direction,
              text = EXCLUDED.text
            """,
            familyId.value(),
            Date.valueOf(weekStart),
            modelVersion,
            i + 1,
            r.feature(),
            r.value(),
            r.contribution(),
            r.unit(),
            r.direction(),
            r.text());
      }
    }
  }
}
