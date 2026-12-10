package com.heatcheck.application.port;

import com.heatcheck.application.service.HeatCheckApplicationService;
import java.time.LocalDate;
import java.util.Optional;

/** Port for caching hot watchlist pages with explicit TTL and epoch-based invalidation. */
public interface WatchlistCachePort {

  Optional<HeatCheckApplicationService.WatchlistPage> get(
      LocalDate weekStart, double minRisk, int page, int size);

  void put(
      LocalDate weekStart,
      double minRisk,
      int page,
      int size,
      HeatCheckApplicationService.WatchlistPage value);

  static WatchlistCachePort noop() {
    return new WatchlistCachePort() {
      @Override
      public Optional<HeatCheckApplicationService.WatchlistPage> get(
          LocalDate weekStart, double minRisk, int page, int size) {
        return Optional.empty();
      }

      @Override
      public void put(
          LocalDate weekStart,
          double minRisk,
          int page,
          int size,
          HeatCheckApplicationService.WatchlistPage value) {}
    };
  }
}
