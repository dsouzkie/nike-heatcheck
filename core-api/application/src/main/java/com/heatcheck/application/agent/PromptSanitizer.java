package com.heatcheck.application.agent;

import java.util.regex.Pattern;

/**
 * Prompt-injection hygiene utilities (ADR-0023): strips control characters and neutralizes
 * delimiter tags inside untrusted tool outputs, family names, and SHAP reason text.
 */
public final class PromptSanitizer {

  private static final Pattern CONTROL_CHARS =
      Pattern.compile("[\\x00-\\x08\\x0B\\x0C\\x0E-\\x1F\\x7F]");
  private static final Pattern TAG_OPEN = Pattern.compile("(?i)<\\s*tool_data\\b");
  private static final Pattern TAG_CLOSE = Pattern.compile("(?i)</\\s*tool_data\\s*>");

  private PromptSanitizer() {}

  public static String sanitizeText(String raw) {
    if (raw == null) {
      return "";
    }
    String cleaned = CONTROL_CHARS.matcher(raw).replaceAll("");
    cleaned = TAG_OPEN.matcher(cleaned).replaceAll("[tool_data");
    cleaned = TAG_CLOSE.matcher(cleaned).replaceAll("[/tool_data]");
    return cleaned;
  }

  public static String wrapToolOutput(String toolName, String payloadJson) {
    String safeTool = sanitizeText(toolName).replace("\"", "");
    String safePayload = sanitizeText(payloadJson);
    return "<tool_data source=\"" + safeTool + "\">\n" + safePayload + "\n</tool_data>";
  }
}
