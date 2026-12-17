package com.heatcheck.adapters.observability;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.security.SecureRandom;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * Propagates W3C {@code traceparent} across {@code web -> core-api -> ml-service} (ADR-0027).
 *
 * <p>Populates SLF4J MDC {@code trace_id} and {@code span_id} for structured JSON logs, echoes
 * {@code X-Trace-Id} on responses, and exposes {@link #currentTraceparent()} for outgoing HTTP
 * clients.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class TraceContextFilter extends OncePerRequestFilter {

  private static final Logger log = LoggerFactory.getLogger(TraceContextFilter.class);
  public static final String TRACEPARENT_HEADER = "traceparent";
  public static final String TRACE_ID_HEADER = "X-Trace-Id";
  public static final String MDC_TRACE_ID = "trace_id";
  public static final String MDC_SPAN_ID = "span_id";

  private static final Pattern W3C_TRACEPARENT =
      Pattern.compile("^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$");
  private static final SecureRandom RNG = new SecureRandom();

  @Override
  protected void doFilterInternal(
      HttpServletRequest request, HttpServletResponse response, FilterChain filterChain)
      throws ServletException, IOException {
    String incoming = request.getHeader(TRACEPARENT_HEADER);
    String traceId = extractTraceId(incoming);
    if (traceId == null) {
      traceId = randomHex(16); // 32 hex chars
    }
    String spanId = randomHex(8); // 16 hex chars

    MDC.put(MDC_TRACE_ID, traceId);
    MDC.put(MDC_SPAN_ID, spanId);
    response.setHeader(TRACE_ID_HEADER, traceId);

    long startNs = System.nanoTime();
    try {
      filterChain.doFilter(request, response);
    } finally {
      long elapsedMs = (System.nanoTime() - startNs) / 1_000_000L;
      log.info(
          "http_request method={} uri={} status={} duration_ms={}",
          request.getMethod(),
          request.getRequestURI(),
          response.getStatus(),
          elapsedMs);
      MDC.remove(MDC_TRACE_ID);
      MDC.remove(MDC_SPAN_ID);
    }
  }

  public static String extractTraceId(String traceparent) {
    if (traceparent == null || traceparent.isBlank()) {
      return null;
    }
    Matcher m = W3C_TRACEPARENT.matcher(traceparent.trim().toLowerCase());
    if (!m.matches()) {
      return null;
    }
    String candidate = m.group(1);
    return "00000000000000000000000000000000".equals(candidate) ? null : candidate;
  }

  /** Builds an outgoing W3C traceparent header preserving the current MDC trace_id. */
  public static String currentTraceparent() {
    String traceId = MDC.get(MDC_TRACE_ID);
    if (traceId == null || traceId.length() != 32) {
      traceId = randomHex(16);
    }
    String childSpanId = randomHex(8);
    return "00-" + traceId + "-" + childSpanId + "-01";
  }

  private static String randomHex(int byteLen) {
    byte[] bytes = new byte[byteLen];
    RNG.nextBytes(bytes);
    StringBuilder sb = new StringBuilder(byteLen * 2);
    for (byte b : bytes) {
      sb.append(String.format("%02x", b));
    }
    return sb.toString();
  }
}
