package com.heatcheck.adapters.web;

import com.heatcheck.domain.IdempotencyConflictException;
import com.heatcheck.domain.InvalidSimulationException;
import com.heatcheck.domain.InvalidTransitionException;
import com.heatcheck.domain.MlServiceUnavailableException;
import com.heatcheck.domain.NotFoundException;
import com.heatcheck.domain.RateLimitExceededException;
import java.net.URI;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

  @ExceptionHandler(NotFoundException.class)
  public ResponseEntity<ProblemDetail> handleNotFound(NotFoundException ex) {
    return problem(HttpStatus.NOT_FOUND, "not-found", "Resource Not Found", ex.getMessage());
  }

  @ExceptionHandler(IdempotencyConflictException.class)
  public ResponseEntity<ProblemDetail> handleIdempotencyConflict(IdempotencyConflictException ex) {
    return problem(
        HttpStatus.CONFLICT, "idempotency-conflict", "Idempotency Conflict", ex.getMessage());
  }

  @ExceptionHandler(InvalidTransitionException.class)
  public ResponseEntity<ProblemDetail> handleInvalidTransition(InvalidTransitionException ex) {
    return problem(
        HttpStatus.UNPROCESSABLE_ENTITY,
        "invalid-transition",
        "Invalid Flag Transition",
        ex.getMessage());
  }

  @ExceptionHandler(InvalidSimulationException.class)
  public ResponseEntity<ProblemDetail> handleInvalidSimulation(InvalidSimulationException ex) {
    return problem(
        HttpStatus.UNPROCESSABLE_ENTITY,
        "invalid-simulation",
        "Invalid Simulation Request",
        ex.getMessage());
  }

  @ExceptionHandler(RateLimitExceededException.class)
  public ResponseEntity<ProblemDetail> handleRateLimit(RateLimitExceededException ex) {
    ProblemDetail pd =
        ProblemDetail.forStatusAndDetail(HttpStatus.TOO_MANY_REQUESTS, ex.getMessage());
    pd.setType(URI.create("https://heatcheck.dev/problems/rate-limit-exceeded"));
    pd.setTitle("Rate Limit Exceeded");
    pd.setProperty("retryAfterSeconds", ex.retryAfterSeconds());
    return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
        .header(HttpHeaders.RETRY_AFTER, String.valueOf(ex.retryAfterSeconds()))
        .contentType(MediaType.APPLICATION_PROBLEM_JSON)
        .body(pd);
  }

  @ExceptionHandler(PayloadTooLargeException.class)
  public ResponseEntity<ProblemDetail> handlePayloadTooLarge(PayloadTooLargeException ex) {
    return problem(
        HttpStatus.PAYLOAD_TOO_LARGE, "payload-too-large", "Payload Too Large", ex.getMessage());
  }

  @ExceptionHandler(MlServiceUnavailableException.class)
  public ResponseEntity<ProblemDetail> handleMlServiceUnavailable(
      MlServiceUnavailableException ex) {
    return problem(
        HttpStatus.SERVICE_UNAVAILABLE,
        "ml-service-unavailable",
        "ML Service Unavailable",
        ex.getMessage());
  }

  @ExceptionHandler({IllegalArgumentException.class, MethodArgumentNotValidException.class})
  public ResponseEntity<ProblemDetail> handleBadRequest(Exception ex) {
    return problem(HttpStatus.BAD_REQUEST, "bad-request", "Invalid Request", ex.getMessage());
  }

  private ResponseEntity<ProblemDetail> problem(
      HttpStatus status, String slug, String title, String detail) {
    ProblemDetail pd = ProblemDetail.forStatusAndDetail(status, detail);
    pd.setType(URI.create("https://heatcheck.dev/problems/" + slug));
    pd.setTitle(title);
    return ResponseEntity.status(status).contentType(MediaType.APPLICATION_PROBLEM_JSON).body(pd);
  }
}
