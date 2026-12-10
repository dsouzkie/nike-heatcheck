package com.heatcheck.application.agent;

import java.util.Collection;
import java.util.Map;
import java.util.TreeMap;

/**
 * Minimal deterministic canonical JSON serializer in {@code :application} (zero external deps,
 * sorted map keys for stable replay hashing).
 */
public final class SimpleJson {

  private SimpleJson() {}

  public static String canonical(Object value) {
    StringBuilder sb = new StringBuilder();
    appendValue(sb, value);
    return sb.toString();
  }

  @SuppressWarnings("unchecked")
  private static void appendValue(StringBuilder sb, Object value) {
    if (value == null) {
      sb.append("null");
    } else if (value instanceof String s) {
      appendString(sb, s);
    } else if (value instanceof Number || value instanceof Boolean) {
      sb.append(value);
    } else if (value instanceof Map<?, ?> map) {
      TreeMap<String, Object> sorted = new TreeMap<>();
      for (Map.Entry<?, ?> e : map.entrySet()) {
        sorted.put(String.valueOf(e.getKey()), e.getValue());
      }
      sb.append('{');
      boolean first = true;
      for (Map.Entry<String, Object> e : sorted.entrySet()) {
        if (!first) {
          sb.append(',');
        }
        first = false;
        appendString(sb, e.getKey());
        sb.append(':');
        appendValue(sb, e.getValue());
      }
      sb.append('}');
    } else if (value instanceof Collection<?> col) {
      sb.append('[');
      boolean first = true;
      for (Object item : col) {
        if (!first) {
          sb.append(',');
        }
        first = false;
        appendValue(sb, item);
      }
      sb.append(']');
    } else {
      appendString(sb, String.valueOf(value));
    }
  }

  private static void appendString(StringBuilder sb, String s) {
    sb.append('"');
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      switch (c) {
        case '"' -> sb.append("\\\"");
        case '\\' -> sb.append("\\\\");
        case '\n' -> sb.append("\\n");
        case '\r' -> sb.append("\\r");
        case '\t' -> sb.append("\\t");
        default -> {
          if (c < 0x20) {
            sb.append(String.format("\\u%04x", (int) c));
          } else {
            sb.append(c);
          }
        }
      }
    }
    sb.append('"');
  }
}
