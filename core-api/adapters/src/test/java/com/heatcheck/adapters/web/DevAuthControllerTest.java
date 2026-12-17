package com.heatcheck.adapters.web;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.heatcheck.adapters.config.SecurityConfig;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;

/**
 * Verifies {@link DevAuthController} is active under {@code dev} profile and returns HTTP 404 under
 * both {@code default} and {@code prod} profiles (ADR-0025).
 */
class DevAuthControllerTest {

  @Nested
  @WebMvcTest(controllers = DevAuthController.class)
  @Import({SecurityConfig.class, GlobalExceptionHandler.class})
  @ActiveProfiles("dev")
  class DevProfile {
    @Autowired private MockMvc mvc;

    @Test
    void issuesShortLivedJwtInDevProfile() throws Exception {
      mvc.perform(
              post("/v1/dev/token")
                  .contentType(MediaType.APPLICATION_JSON)
                  .content("{\"username\":\"planner-1\",\"role\":\"PLANNER\"}"))
          .andExpect(status().isOk())
          .andExpect(jsonPath("$.token").isNotEmpty())
          .andExpect(jsonPath("$.role").value("PLANNER"))
          .andExpect(jsonPath("$.expiresInSeconds").value(DevAuthController.DEV_TOKEN_TTL_SECONDS));
    }

    @Test
    void rejectsUnknownRoleInDevProfile() throws Exception {
      mvc.perform(
              post("/v1/dev/token")
                  .contentType(MediaType.APPLICATION_JSON)
                  .content("{\"username\":\"mallory\",\"role\":\"SUPERUSER\"}"))
          .andExpect(status().isBadRequest());
    }
  }

  @Nested
  @WebMvcTest(controllers = DevAuthController.class)
  @Import({SecurityConfig.class, GlobalExceptionHandler.class})
  class DefaultProfile {
    @Autowired private MockMvc mvc;

    @Test
    void returns404UnderDefaultProfile() throws Exception {
      mvc.perform(
              post("/v1/dev/token")
                  .contentType(MediaType.APPLICATION_JSON)
                  .content("{\"username\":\"planner-1\",\"role\":\"PLANNER\"}"))
          .andExpect(status().isNotFound());
    }
  }

  @Nested
  @WebMvcTest(controllers = DevAuthController.class)
  @Import({SecurityConfig.class, GlobalExceptionHandler.class})
  @ActiveProfiles("prod")
  @TestPropertySource(
      properties = "heatcheck.jwt.secret=prod-non-default-secret-key-at-least-32-chars-long")
  class ProdProfile {
    @Autowired private MockMvc mvc;

    @Test
    void returns404UnderProdProfile() throws Exception {
      mvc.perform(
              post("/v1/dev/token")
                  .contentType(MediaType.APPLICATION_JSON)
                  .content("{\"username\":\"planner-1\",\"role\":\"PLANNER\"}"))
          .andExpect(status().isNotFound());
    }
  }
}
