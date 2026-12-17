package com.heatcheck.adapters.web;

import com.heatcheck.adapters.config.SecurityConfig;
import com.heatcheck.domain.Role;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Base64;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Dev/test-only mock JWT issuer ({@code POST /v1/dev/token}, ADR-0025). Never registered under
 * {@code default} or {@code prod} profiles (returns 404). Real IdP is explicitly out of scope.
 */
@RestController
@Profile({"dev", "test"})
@RequestMapping("/v1/dev")
public class DevAuthController {

  public static final long DEV_TOKEN_TTL_SECONDS = 900L; // 15 minutes

  private final String jwtSecret;

  public DevAuthController(
      @Value("${heatcheck.jwt.secret:" + SecurityConfig.DEV_DEFAULT_JWT_SECRET + "}")
          String jwtSecret) {
    this.jwtSecret = jwtSecret;
  }

  @PostMapping("/token")
  public DevTokenResponse issueDevToken(@Valid @RequestBody DevTokenRequest req) throws Exception {
    long now = Instant.now().getEpochSecond();
    long exp = now + DEV_TOKEN_TTL_SECONDS;
    String headerJson = "{\"alg\":\"HS256\",\"typ\":\"JWT\"}";
    String safeSub = req.username().replace("\"", "");
    String payloadJson =
        "{\"sub\":\""
            + safeSub
            + "\",\"role\":\""
            + req.role().name()
            + "\",\"iat\":"
            + now
            + ",\"exp\":"
            + exp
            + "}";
    String signingInput = base64Url(headerJson) + "." + base64Url(payloadJson);
    Mac mac = Mac.getInstance("HmacSHA256");
    mac.init(new SecretKeySpec(jwtSecret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
    String sig =
        Base64.getUrlEncoder()
            .withoutPadding()
            .encodeToString(mac.doFinal(signingInput.getBytes(StandardCharsets.UTF_8)));
    return new DevTokenResponse(
        signingInput + "." + sig, safeSub, req.role().name(), DEV_TOKEN_TTL_SECONDS);
  }

  private static String base64Url(String text) {
    return Base64.getUrlEncoder()
        .withoutPadding()
        .encodeToString(text.getBytes(StandardCharsets.UTF_8));
  }

  public record DevTokenRequest(@NotBlank @Size(max = 64) String username, @NotNull Role role) {}

  public record DevTokenResponse(
      String token, String username, String role, long expiresInSeconds) {}
}
