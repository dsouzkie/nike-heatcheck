import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://core-api:8080";
const JWT = __ENV.JWT || "";
const RATE = Number(__ENV.RATE || 25);
const DURATION = __ENV.DURATION || "30s";

const FAMILIES = ["0828047", "0851062", "0864500", "0852300", "0798407"];

// Open-model mixed read/write scenario: 60% watchlist, 20% detail, 10% explain, 10% what-if.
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
    "http_req_duration{phase:measure,route:GET /v1/families}": ["p(95)<200"],
    "http_req_failed{phase:measure}": ["rate<0.02"],
  },
};

export default function () {
  const roll = Math.random();
  const fam = FAMILIES[Math.floor(Math.random() * FAMILIES.length)];
  const headers = {
    Authorization: `Bearer ${JWT}`,
    Accept: "application/json",
  };

  if (roll < 0.6) {
    const res = http.get(`${BASE_URL}/v1/families?page=0&size=20`, {
      headers,
      tags: { route: "GET /v1/families" },
    });
    check(res, { "watchlist 200": (r) => r.status === 200 });
  } else if (roll < 0.8) {
    const res = http.get(`${BASE_URL}/v1/families/${fam}`, {
      headers,
      tags: { route: "GET /v1/families/{id}" },
    });
    check(res, { "detail 200": (r) => r.status === 200 });
  } else if (roll < 0.9) {
    const res = http.get(`${BASE_URL}/v1/families/${fam}/explanation?week=2020-05-25`, {
      headers,
      tags: { route: "GET /v1/families/{id}/explanation" },
    });
    check(res, { "explain 200": (r) => r.status === 200 });
  } else {
    const key = `k6-${__VU}-${__ITER}-${Date.now()}`;
    const payload = JSON.stringify({
      familyId: fam,
      week: "2020-05-25",
      edits: [{ feature: "active_variants", mode: "set", value: 4.0 }],
    });
    const res = http.post(`${BASE_URL}/v1/simulations`, payload, {
      headers: {
        ...headers,
        "Content-Type": "application/json",
        "Idempotency-Key": key,
      },
      tags: { route: "POST /v1/simulations" },
    });
    check(res, { "sim 200 or 429": (r) => r.status === 200 || r.status === 429 });
  }
}
