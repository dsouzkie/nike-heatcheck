import React from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { PillButton } from "./PillButton";

export const NON_AFFILIATION_FOOTER =
  "HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.";

export function Layout({ children }: { children: React.ReactNode }) {
  const { session, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  return (
    <div className="hc-shell">
      <header className="hc-header">
        <div className="hc-header-inner">
          <NavLink to="/" className="hc-brand">
            HEAT CHECK
          </NavLink>
          <nav className="hc-nav" aria-label="Primary navigation">
            <NavLink to="/" end>
              Watchlist
            </NavLink>
            <NavLink to="/model">Model Health</NavLink>
            <NavLink to="/case-study">Case Study</NavLink>
            <NavLink to="/about">About &amp; Limitations</NavLink>
          </nav>
          <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
            {session ? (
              <>
                <span style={{ fontSize: "13px", color: "var(--mute)" }}>
                  {session.username} ({session.role})
                </span>
                <PillButton
                  variant="secondary"
                  size="sm"
                  onClick={handleLogout}
                >
                  Sign out
                </PillButton>
              </>
            ) : (
              <NavLink
                to="/login"
                className="pill-btn pill-btn--primary pill-btn--sm"
              >
                Sign in
              </NavLink>
            )}
          </div>
        </div>
      </header>

      <main className="hc-main">{children}</main>

      <footer className="hc-footer">
        <div className="hc-footer-inner">
          <span>{NON_AFFILIATION_FOOTER}</span>
          <span className="mono" style={{ fontSize: "12px" }}>
            Phase 6a · Horizon 4w
          </span>
        </div>
      </footer>
    </div>
  );
}
