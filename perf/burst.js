import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://core-api:8080";
const JWT = __ENV.JWT || "";

// Open-model burst scenario: warm-up -> sharp 120 req/s spike -> recovery.
export const options = {
  scenarios: {
    warmup: {
      executor: "constant-arrival-rate",
      rate: 10,
      timeUnit: "1s",
      duration: "10s",
      preAllocatedVUs: 10,
      maxVUs: 30,
      tags: { phase: "warmup" },
    },
    burst_measure: {
      executor: "ramping-arrival-rate",
      startTime: "10s",
      startRate: 20,
      timeUnit: "1s",
      preAllocatedVUs: 40,
      maxVUs: 150,
      stages: [
        { target: 120, duration: "5s" },
        { target: 120, duration: "15s" },
        { target: 20, duration: "10s" },
      ],
      tags: { phase: "measure" },
    },
  },
  thresholds: {
    "http_req_failed{phase:measure}": ["rate<0.01"],
  },
};

export default function () {
  const page = Math.floor(Math.random() * 5);
  const res = http.get(`${BASE_URL}/v1/families?page=${page}&size=20`, {
    headers: { Authorization: `Bearer ${JWT}` },
    tags: { route: "GET /v1/families" },
  });
  check(res, { "burst 200": (r) => r.status === 200 });
}
