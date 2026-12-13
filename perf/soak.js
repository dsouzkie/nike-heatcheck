import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://core-api:8080";
const JWT = __ENV.JWT || "";
const SOAK_DURATION = __ENV.SOAK_DURATION || "60s";

// Open-model soak scenario: sustained steady load to surface memory/connection leaks.
export const options = {
  scenarios: {
    warmup: {
      executor: "constant-arrival-rate",
      rate: 15,
      timeUnit: "1s",
      duration: "10s",
      preAllocatedVUs: 15,
      maxVUs: 30,
      tags: { phase: "warmup" },
    },
    soak_measure: {
      executor: "constant-arrival-rate",
      startTime: "10s",
      rate: 30,
      timeUnit: "1s",
      duration: SOAK_DURATION,
      preAllocatedVUs: 25,
      maxVUs: 80,
      tags: { phase: "measure" },
    },
  },
  thresholds: {
    "http_req_duration{phase:measure}": ["p(95)<200"],
    "http_req_failed{phase:measure}": ["rate<0.005"],
  },
};

export default function () {
  const page = Math.floor(Math.random() * 10);
  const res = http.get(`${BASE_URL}/v1/families?page=${page}&size=20`, {
    headers: { Authorization: `Bearer ${JWT}` },
    tags: { route: "GET /v1/families" },
  });
  check(res, { "soak 200": (r) => r.status === 200 });
}
