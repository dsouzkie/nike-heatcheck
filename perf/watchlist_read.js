import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://core-api:8080";
const JWT = __ENV.JWT || "";
const RATE = Number(__ENV.RATE || 50);
const DURATION = __ENV.DURATION || "30s";

// Open-model read-heavy Watchlist scenario: warm-up excluded from measured thresholds.
export const options = {
  scenarios: {
    warmup: {
      executor: "constant-arrival-rate",
      rate: 20,
      timeUnit: "1s",
      duration: "10s",
      preAllocatedVUs: 10,
      maxVUs: 30,
      tags: { phase: "warmup" },
    },
    measure: {
      executor: "constant-arrival-rate",
      startTime: "10s",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: 25,
      maxVUs: 100,
      tags: { phase: "measure" },
    },
  },
  thresholds: {
    "http_req_duration{phase:measure}": ["p(95)<200"],
    "http_req_failed{phase:measure}": ["rate<0.005"],
  },
};

export default function () {
  const page = Math.floor(Math.random() * 5);
  const res = http.get(`${BASE_URL}/v1/families?page=${page}&size=20`, {
    headers: {
      Authorization: `Bearer ${JWT}`,
      Accept: "application/json",
    },
    tags: { route: "GET /v1/families" },
  });
  check(res, { "status is 200": (r) => r.status === 200 });
}
