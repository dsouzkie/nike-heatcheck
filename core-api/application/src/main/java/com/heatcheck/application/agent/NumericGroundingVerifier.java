package com.heatcheck.application.agent;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Deterministic numeric and family-ID grounding verifier in {@code :application} (ADR-0023).
 *
 * <p>Key invariants:
 *
 * <ul>
 *   <li>Percentages ({@code P%}) match ONLY {@code v * 100} from fraction fields (never bare fields
 *       like {@code rank = 3}).
 *   <li>Bare numbers match ONLY bare numeric fields (and explicit list-length counts).
 *   <li>Handles thousands separators, Unicode minus signs, ranges, and English number words.
 *   <li>Ignores 7-digit family IDs, UUIDs, ISO dates, model version tokens, markdown list ordinals,
 *       and fixed 4-week horizon mentions.
 *   <li>Checks every cited 7-digit family ID against tool results and the user's question.
 * </ul>
 */
public class NumericGroundingVerifier {

  private static final Pattern FAMILY_ID = Pattern.compile("\\b0\\d{6}\\b");
  private static final Pattern UUID_PATTERN =
      Pattern.compile(
          "\\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\\b");
  private static final Pattern ISO_DATE = Pattern.compile("\\b\\d{4}-\\d{2}-\\d{2}\\b");
  private static final Pattern MODEL_VERSION =
      Pattern.compile("(?i)\\b(?:lgbm-[a-z0-9-]+|v\\d+(?:\\.\\d+)*)\\b");
  private static final Pattern LIST_ORDINAL = Pattern.compile("(?m)^\\s*\\d+\\.\\s+");
  private static final Pattern HORIZON_MENTION =
      Pattern.compile("(?i)\\b(?:4[-\\s]?weeks?|N\\s*=\\s*4)\\b");

  // Ranges like "10-20%" or "10 to 20%" -> "10% 20%"
  private static final Pattern PERCENT_RANGE =
      Pattern.compile(
          "(\\d+(?:,\\d{3})*(?:\\.\\d+)?)\\s*(?:-|to)\\s*(\\d+(?:,\\d{3})*(?:\\.\\d+)?)%");
  // Bare numeric ranges like "0.15-0.30" (unsigned lower bound) -> "0.15 0.30"
  private static final Pattern BARE_RANGE =
      Pattern.compile(
          "(?<![\\w.-])(\\d+(?:,\\d{3})*(?:\\.\\d+)?)\\s*-\\s*(\\d+(?:,\\d{3})*(?:\\.\\d+)?)\\b");

  private static final Pattern THOUSANDS = Pattern.compile("(?<=\\d),(?=\\d{3}\\b)");
  private static final Pattern PERCENT_WORD = Pattern.compile("(?i)\\s+percent\\b");
  private static final Pattern NUMBER_TOKEN =
      Pattern.compile("(?<![A-Za-z0-9_])([+-]?\\d+(?:\\.\\d+)?)(%)?(?![A-Za-z0-9_])");
  private static final Pattern ORDINAL_TOKEN =
      Pattern.compile("(?i)(?<![A-Za-z0-9_])(\\d+)(?:st|nd|rd|th)(?![A-Za-z0-9_])");
  private static final Pattern COUNT_NOUN_ADJACENT =
      Pattern.compile(
          "(?i)(?<![A-Za-z0-9_.-])(\\d+)\\s+(?:(?:key|top|main|flagged|product|shap|matched|returned)\\s+){0,2}"
              + "(?:families|family|reasons|reason|drivers|driver|items|item|results|result|edits|edit|flags|flag)\\b");

  private static final Map<String, String> NUMBER_WORDS = new LinkedHashMap<>();

  static {
    NUMBER_WORDS.put("twenty", "20");
    NUMBER_WORDS.put("thirty", "30");
    NUMBER_WORDS.put("forty", "40");
    NUMBER_WORDS.put("fifty", "50");
    NUMBER_WORDS.put("sixty", "60");
    NUMBER_WORDS.put("seventy", "70");
    NUMBER_WORDS.put("eighty", "80");
    NUMBER_WORDS.put("ninety", "90");
    NUMBER_WORDS.put("hundred", "100");
    NUMBER_WORDS.put("nineteen", "19");
    NUMBER_WORDS.put("eighteen", "18");
    NUMBER_WORDS.put("seventeen", "17");
    NUMBER_WORDS.put("sixteen", "16");
    NUMBER_WORDS.put("fifteen", "15");
    NUMBER_WORDS.put("fourteen", "14");
    NUMBER_WORDS.put("thirteen", "13");
    NUMBER_WORDS.put("twelve", "12");
    NUMBER_WORDS.put("eleven", "11");
    NUMBER_WORDS.put("ten", "10");
    NUMBER_WORDS.put("nine", "9");
    NUMBER_WORDS.put("eight", "8");
    NUMBER_WORDS.put("seven", "7");
    NUMBER_WORDS.put("six", "6");
    NUMBER_WORDS.put("five", "5");
    NUMBER_WORDS.put("four", "4");
    NUMBER_WORDS.put("three", "3");
    NUMBER_WORDS.put("two", "2");
    NUMBER_WORDS.put("one", "1");
    NUMBER_WORDS.put("zero", "0");
  }

  public VerificationResult verify(String candidateAnswer, GroundingContext ctx) {
    if (candidateAnswer == null || candidateAnswer.isBlank()) {
      return new VerificationResult(true, List.of(), List.of());
    }

    // 1. Verify cited 7-digit family IDs
    List<String> unverifiedFamilyIds = new ArrayList<>();
    Matcher famMatcher = FAMILY_ID.matcher(candidateAnswer);
    while (famMatcher.find()) {
      String id = famMatcher.group();
      if (!ctx.allowedFamilyIds().contains(id) && !unverifiedFamilyIds.contains(id)) {
        unverifiedFamilyIds.add(id);
      }
    }

    // 2. Normalize and strip non-claim identifiers
    String text = candidateAnswer;
    // Normalize Unicode minus / en-dash / em-dash to ASCII '-'
    text = text.replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-');
    text = UUID_PATTERN.matcher(text).replaceAll(" ");
    text = ISO_DATE.matcher(text).replaceAll(" ");
    text = FAMILY_ID.matcher(text).replaceAll(" ");
    text = MODEL_VERSION.matcher(text).replaceAll(" ");
    text = LIST_ORDINAL.matcher(text).replaceAll(" ");
    text = HORIZON_MENTION.matcher(text).replaceAll(" ");
    // Strip any explicit model version strings registered in context
    for (String mv : ctx.ignoredTokens()) {
      if (mv != null && !mv.isBlank()) {
        text = text.replace(mv, " ");
      }
    }

    // Normalize English number words (only standalone words) and "percent" -> "%"
    text = normalizeNumberWords(text);
    text = PERCENT_WORD.matcher(text).replaceAll("%");

    // Expand ranges before extracting numbers
    text = PERCENT_RANGE.matcher(text).replaceAll("$1% $2%");
    text = BARE_RANGE.matcher(text).replaceAll("$1 $2");
    text = THOUSANDS.matcher(text).replaceAll("");

    // Strip listLengthCounts ONLY when immediately adjacent to a count noun (e.g. "2 families",
    // "3 reasons", "2 results") so bare ranks like "ranked 2" cannot collide with listLengthCounts.
    if (!ctx.listLengthCounts().isEmpty()) {
      Matcher cm = COUNT_NOUN_ADJACENT.matcher(text);
      StringBuilder sb = new StringBuilder();
      while (cm.find()) {
        int n = Integer.parseInt(cm.group(1));
        if (ctx.listLengthCounts().contains(n)) {
          cm.appendReplacement(sb, " ");
        } else {
          cm.appendReplacement(sb, Matcher.quoteReplacement(cm.group(0)));
        }
      }
      cm.appendTail(sb);
      text = sb.toString();
    }

    // 3. Extract ordinals (1st/2nd/3rd/4th...) as rank claims grounded ONLY against rankValues
    List<String> unverifiedNumbers = new ArrayList<>();
    Matcher ordMatcher = ORDINAL_TOKEN.matcher(text);
    StringBuilder afterOrdinals = new StringBuilder();
    while (ordMatcher.find()) {
      String ordToken = ordMatcher.group(0);
      int ordNum = Integer.parseInt(ordMatcher.group(1));
      if (!ctx.rankValues().contains(ordNum) && !unverifiedNumbers.contains(ordToken)) {
        unverifiedNumbers.add(ordToken);
      }
      ordMatcher.appendReplacement(afterOrdinals, " ");
    }
    ordMatcher.appendTail(afterOrdinals);
    text = afterOrdinals.toString();

    // 4. Extract and match numeric claims with strict percent vs. bare separation
    Matcher m = NUMBER_TOKEN.matcher(text);
    while (m.find()) {
      String rawNum = m.group(1);
      boolean isPercent = m.group(2) != null;
      String token = isPercent ? rawNum + "%" : rawNum;

      double parsed;
      try {
        parsed = Double.parseDouble(rawNum);
      } catch (NumberFormatException ex) {
        continue;
      }
      int decimals = countDecimals(rawNum);
      double tol = 0.5 * Math.pow(10.0, -decimals) + 1e-6;

      boolean matched;
      if (isPercent) {
        matched = matchesAnyPercent(parsed, tol, ctx);
      } else {
        matched = matchesAnyBare(parsed, tol, ctx);
      }
      if (!matched && !unverifiedNumbers.contains(token)) {
        unverifiedNumbers.add(token);
      }
    }

    boolean verified = unverifiedNumbers.isEmpty() && unverifiedFamilyIds.isEmpty();
    return new VerificationResult(
        verified, List.copyOf(unverifiedNumbers), List.copyOf(unverifiedFamilyIds));
  }

  private static boolean matchesAnyPercent(double parsedPct, double tol, GroundingContext ctx) {
    for (double frac : ctx.fractionValues()) {
      if (Math.abs(parsedPct - (frac * 100.0)) <= tol) {
        return true;
      }
    }
    for (double userPct : ctx.userPercentValues()) {
      if (Math.abs(parsedPct - userPct) <= tol) {
        return true;
      }
    }
    return false;
  }

  private static boolean matchesAnyBare(double parsed, double tol, GroundingContext ctx) {
    for (double bare : ctx.bareValues()) {
      if (Math.abs(parsed - bare) <= tol) {
        return true;
      }
    }
    return false;
  }

  private static int countDecimals(String num) {
    int dot = num.indexOf('.');
    return dot < 0 ? 0 : (num.length() - dot - 1);
  }

  private static String normalizeNumberWords(String input) {
    String out = input;
    for (Map.Entry<String, String> entry : NUMBER_WORDS.entrySet()) {
      Pattern p = Pattern.compile("(?i)\\b" + entry.getKey() + "\\b");
      out = p.matcher(out).replaceAll(entry.getValue());
    }
    return out;
  }

  public static Set<String> extractFamilyIds(String text) {
    Set<String> ids = new HashSet<>();
    if (text == null) {
      return ids;
    }
    Matcher m = FAMILY_ID.matcher(text);
    while (m.find()) {
      ids.add(m.group());
    }
    return ids;
  }

  /** Extracts explicit percentages from the user's question (e.g., "cut 20% of variants"). */
  public static Set<Double> extractUserPercents(String question) {
    Set<Double> pcts = new HashSet<>();
    if (question == null) {
      return pcts;
    }
    String norm = PERCENT_WORD.matcher(question.toLowerCase(Locale.ROOT)).replaceAll("%");
    Matcher m = Pattern.compile("([+-]?\\d+(?:\\.\\d+)?)%").matcher(norm);
    while (m.find()) {
      try {
        pcts.add(Double.parseDouble(m.group(1)));
      } catch (NumberFormatException ignored) {
        // ignore
      }
    }
    return pcts;
  }

  public record GroundingContext(
      Set<Double> fractionValues,
      Set<Double> bareValues,
      Set<Integer> rankValues,
      Set<Integer> listLengthCounts,
      Set<Double> userPercentValues,
      Set<String> allowedFamilyIds,
      Set<String> ignoredTokens) {

    public static Builder builder() {
      return new Builder();
    }

    public static final class Builder {
      private final Set<Double> fractionValues = new HashSet<>();
      private final Set<Double> bareValues = new HashSet<>();
      private final Set<Integer> rankValues = new HashSet<>();
      private final Set<Integer> listLengthCounts = new HashSet<>();
      private final Set<Double> userPercentValues = new HashSet<>();
      private final Set<String> allowedFamilyIds = new HashSet<>();
      private final Set<String> ignoredTokens = new HashSet<>();

      public Builder addFraction(double v) {
        fractionValues.add(v);
        // Fraction fields can also be cited as bare decimals (e.g. 0.56), NOT as bare *100
        bareValues.add(v);
        return this;
      }

      public Builder addBare(double v) {
        bareValues.add(v);
        return this;
      }

      public Builder addRank(int rank) {
        rankValues.add(rank);
        bareValues.add((double) rank);
        return this;
      }

      public Builder addListLength(int count) {
        listLengthCounts.add(count);
        return this;
      }

      public Builder addUserPercent(double pct) {
        userPercentValues.add(pct);
        return this;
      }

      public Builder addFamilyId(String id) {
        if (id != null && !id.isBlank()) {
          allowedFamilyIds.add(id);
        }
        return this;
      }

      public Builder addIgnoredToken(String token) {
        if (token != null && !token.isBlank()) {
          ignoredTokens.add(token);
        }
        return this;
      }

      public GroundingContext build() {
        return new GroundingContext(
            Set.copyOf(fractionValues),
            Set.copyOf(bareValues),
            Set.copyOf(rankValues),
            Set.copyOf(listLengthCounts),
            Set.copyOf(userPercentValues),
            Set.copyOf(allowedFamilyIds),
            Set.copyOf(ignoredTokens));
      }
    }
  }

  public record VerificationResult(
      boolean verified, List<String> unverifiedNumbers, List<String> unverifiedFamilyIds) {}
}
