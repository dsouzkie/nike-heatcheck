package com.heatcheck.adapters.messaging;

import java.nio.charset.StandardCharsets;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.ConcurrentKafkaListenerContainerFactory;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.kafka.support.ExponentialBackOffWithMaxRetries;

@Configuration
@ConditionalOnProperty(
    name = "heatcheck.kafka.enabled",
    havingValue = "true",
    matchIfMissing = true)
public class KafkaConfig {

  public static final String DLT_REASON_HEADER = "x-heatcheck-dlt-reason";

  @Bean
  ConcurrentKafkaListenerContainerFactory<String, String> flagKafkaListenerContainerFactory(
      ConsumerFactory<String, String> consumerFactory,
      KafkaTemplate<String, String> kafkaTemplate,
      @Value("${heatcheck.kafka.retry-max-attempts:4}") int maxRetries,
      @Value("${heatcheck.kafka.retry-initial-interval-ms:250}") long initialIntervalMs,
      @Value("${heatcheck.kafka.retry-multiplier:2.0}") double multiplier) {

    DeadLetterPublishingRecoverer recoverer =
        new DeadLetterPublishingRecoverer(
            kafkaTemplate, (rec, ex) -> new TopicPartition(rec.topic() + ".dlt", rec.partition()));
    recoverer.setHeadersFunction(
        (rec, ex) -> {
          RecordHeaders headers = new RecordHeaders();
          headers.add(DLT_REASON_HEADER, classifyDltReason(ex).getBytes(StandardCharsets.UTF_8));
          return headers;
        });

    ExponentialBackOffWithMaxRetries backOff = new ExponentialBackOffWithMaxRetries(maxRetries);
    backOff.setInitialInterval(initialIntervalMs);
    backOff.setMultiplier(multiplier);
    backOff.setMaxInterval(5000L);

    DefaultErrorHandler errorHandler = new DefaultErrorHandler(recoverer, backOff);
    errorHandler.addNotRetryableExceptions(NonRetryableFlagEventException.class);

    ConcurrentKafkaListenerContainerFactory<String, String> factory =
        new ConcurrentKafkaListenerContainerFactory<>();
    factory.setConsumerFactory(consumerFactory);
    factory.setCommonErrorHandler(errorHandler);
    return factory;
  }

  static String classifyDltReason(Throwable ex) {
    Throwable cur = ex;
    while (cur != null) {
      if (cur instanceof MissingParentScoreException) {
        return "MISSING_PARENT_SCORE";
      }
      if (cur instanceof NonRetryableFlagEventException) {
        String msg = cur.getMessage() != null ? cur.getMessage() : "";
        return msg.contains("schema_version") ? "UNSUPPORTED_SCHEMA_VERSION" : "MALFORMED_PAYLOAD";
      }
      cur = cur.getCause();
    }
    return "CONSUMER_ERROR";
  }
}
