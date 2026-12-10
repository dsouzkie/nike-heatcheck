import React, { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { PillButton } from "../components/PillButton";

interface LocationState {
  from?: { pathname: string; search?: string };
}

export function LoginPage() {
  const { loginDev } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as LocationState | null;
  const redirectTo = state?.from
    ? `${state.from.pathname}${state.from.search ?? ""}`
    : "/";

  const allowAdmin = import.meta.env.VITE_ENABLE_ADMIN_LOGIN === "true";

  const [username, setUsername] = useState("planner-demo");
  const [role, setRole] = useState<"PLANNER" | "ADMIN">("PLANNER");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await loginDev(
        username.trim() || "planner-demo",
        allowAdmin ? role : "PLANNER",
      );
      navigate(redirectTo, { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setError(
          "Dev login endpoint (/v1/dev/token) is disabled on this server profile (404). Start core-api with SPRING_PROFILES_ACTIVE=dev.",
        );
      } else {
        setError(err instanceof Error ? err.message : "Sign-in failed.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div style={{ maxWidth: "460px", margin: "32px auto" }}>
      <p className="eyebrow">Local Development Authentication</p>
      <h1 className="display-title" style={{ marginBottom: "16px" }}>
        SIGN IN
      </h1>

      <div className="banner" style={{ marginBottom: "24px" }}>
        <strong>In-memory session only (ADR-0025):</strong> Your short-lived
        15-minute dev JWT is held strictly in React memory and never written to{" "}
        <code>localStorage</code>. Refreshing the browser page will log you out.
        Real OIDC/IdP integration is out of scope for this portfolio build.
      </div>

      <form
        onSubmit={handleSubmit}
        className="card"
        style={{ display: "grid", gap: "16px" }}
      >
        <div>
          <label
            htmlFor="hc-username"
            className="eyebrow"
            style={{ display: "block" }}
          >
            Username
          </label>
          <input
            id="hc-username"
            className="hc-input"
            style={{ width: "100%" }}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            maxLength={64}
            required
          />
        </div>

        {allowAdmin ? (
          <div>
            <label
              htmlFor="hc-role"
              className="eyebrow"
              style={{ display: "block" }}
            >
              Role (Dev Flag Enabled)
            </label>
            <select
              id="hc-role"
              className="hc-select"
              style={{ width: "100%" }}
              value={role}
              onChange={(e) => setRole(e.target.value as "PLANNER" | "ADMIN")}
            >
              <option value="PLANNER">PLANNER</option>
              <option value="ADMIN">ADMIN</option>
            </select>
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: "13px", color: "var(--mute)" }}>
            Role: <strong>PLANNER</strong> (ADMIN login is hidden unless{" "}
            <span className="mono">VITE_ENABLE_ADMIN_LOGIN=true</span>).
          </p>
        )}

        {error ? (
          <div
            className="banner banner--danger"
            role="alert"
            style={{ margin: 0 }}
          >
            {error}
          </div>
        ) : null}

        <PillButton type="submit" disabled={submitting}>
          {submitting ? "Signing in..." : "Sign in (Dev Token)"}
        </PillButton>
      </form>
    </div>
  );
}
