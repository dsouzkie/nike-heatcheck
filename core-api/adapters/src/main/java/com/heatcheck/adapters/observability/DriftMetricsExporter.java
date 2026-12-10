package com.heatcheck.adapters.observability;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicReference;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/**
 * Reads {@code metrics/drift_latest.json} produced by the weekly Python drift job and exports
 * bounded-cardinality Prometheus gauges via Micrometer (ADR-0028, no Pushgateway).
 *
 * <p>Only the fixed 29 model feature names are used as {@code feature} tags; {@code family_id} is
 * never emitted as a metric label.
 */
@Component
public class DriftMetricsExporter {

  private static final Logger log = LoggerFactory.getLogger(DriftMetricsExporter.class);

  private final ObjectMapper objectMapper;
  private final MeterRegistry meterRegistry;
  private final AtomicReference<Double> maxPsi = new AtomicReference<>(0.0);
  private final AtomicReference<Double> scorePsi = new AtomicReference<>(0.0);
  private final AtomicReference<Double> statusCode = new AtomicReference<>(-1.0);
  private final AtomicReference<String> statusLabel = new AtomicReference<>("INSUFFICIENT_SAMPLES");
  private final Map<String, AtomicReference<Double>> featurePsi = new ConcurrentHashMap<>();
  private final Map<String, AtomicReference<Double>> featureKs = new ConcurrentHashMap<>();

  public DriftMetricsExporter(ObjectMapper objectMapper, MeterRegistry meterRegistry) {
    this.objectMapper = objectMapper;
    this.meterRegistry = meterRegistry;

    Gauge.builder("heatcheck.drift.max.psi", maxPsi, AtomicReference::get)
        .description("Maximum feature or score PSI for the latest scored week")
        .register(meterRegistry);
    Gauge.builder("heatcheck.drift.score.psi", scorePsi, AtomicReference::get)
        .description("Prediction raw_score PSI against training reference")
        .register(meterRegistry);
    Gauge.builder("heatcheck.drift.status.code", statusCode, AtomicReference::get)
        .description("Drift status code: 0=OK, 1=WARN, 2=CRITICAL, -1=INSUFFICIENT_SAMPLES")
        .register(meterRegistry);

    reload();
  }

  public void reload() {
    JsonNode root = readDriftArtifact();
    if (root == null) {
      return;
    }
    applyDriftJson(root);
  }

  public void applyDriftJson(JsonNode root) {
    String status = root.path("status").asText("INSUFFICIENT_SAMPLES");
    statusLabel.set(status);
    statusCode.set(mapStatusCode(status));
    maxPsi.set(root.path("max_psi").asDouble(0.0));

    JsonNode scoreNode = root.path("score_drift");
    if (scoreNode.isObject() && scoreNode.has("psi") && scoreNode.get("psi").isNumber()) {
      scorePsi.set(scoreNode.get("psi").asDouble());
    }

    JsonNode featuresNode = root.path("features");
    if (featuresNode.isObject()) {
      featuresNode
          .fields()
          .forEachRemaining(
              entry -> {
                String feature = entry.getKey();
                JsonNode val = entry.getValue();
                if (val.has("psi") && val.get("psi").isNumber()) {
                  AtomicReference<Double> ref =
                      featurePsi.computeIfAbsent(
                          feature,
                          k -> {
                            AtomicReference<Double> holder = new AtomicReference<>(0.0);
                            Gauge.builder(
                                    "heatcheck.drift.feature.psi", holder, AtomicReference::get)
                                .description("Weekly feature PSI against fixed training bins")
                                .tag("feature", k)
                                .register(meterRegistry);
                            return holder;
                          });
                  ref.set(val.get("psi").asDouble());
                }
                if (val.has("ks") && val.get("ks").isNumber()) {
                  AtomicReference<Double> ref =
                      featureKs.computeIfAbsent(
                          feature,
                          k -> {
                            AtomicReference<Double> holder = new AtomicReference<>(0.0);
                            Gauge.builder(
                                    "heatcheck.drift.feature.ks", holder, AtomicReference::get)
                                .description("Weekly feature two-sample KS statistic")
                                .tag("feature", k)
                                .register(meterRegistry);
                            return holder;
                          });
                  ref.set(val.get("ks").asDouble());
                }
              });
    }
  }

  public String latestStatus() {
    return statusLabel.get();
  }

  public double latestMaxPsi() {
    return maxPsi.get();
  }

  private static double mapStatusCode(String status) {
    return switch (status) {
      case "OK" -> 0.0;
      case "WARN" -> 1.0;
      case "CRITICAL" -> 2.0;
      default -> -1.0;
    };
  }

  private JsonNode readDriftArtifact() {
    List<Path> candidates =
        List.of(
            Path.of("metrics/drift_latest.json"),
            Path.of("../metrics/drift_latest.json"),
            Path.of("../../metrics/drift_latest.json"));
    for (Path p : candidates) {
      if (Files.isRegularFile(p)) {
        try {
          return objectMapper.readTree(p.toFile());
        } catch (Exception ex) {
          log.warn("Failed to parse drift artifact {}: {}", p, ex.getMessage());
        }
      }
    }
    return null;
  }
}
