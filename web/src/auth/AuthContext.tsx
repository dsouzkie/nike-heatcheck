import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { Navigate, useLocation } from "react-router-dom";
import { configureAuthCallbacks, issueDevToken } from "../api/client";

export interface AuthSession {
  token: string;
  username: string;
  role: "PLANNER" | "ADMIN";
  expiresInSeconds: number;
}

interface AuthContextValue {
  session: AuthSession | null;
  loginDev: (
    username: string,
    role: "PLANNER" | "ADMIN",
  ) => Promise<AuthSession>;
  setManualSession: (session: AuthSession | null) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * In-memory-only JWT auth provider (ADR-0025).
 * Tokens are never persisted to localStorage/sessionStorage; a page refresh logs out.
 */
export function AuthProvider({
  children,
  initialSession = null,
}: {
  children: React.ReactNode;
  initialSession?: AuthSession | null;
}) {
  const [session, setSession] = useState<AuthSession | null>(initialSession);
  const tokenRef = useRef<string | null>(initialSession?.token ?? null);

  useEffect(() => {
    tokenRef.current = session?.token ?? null;
  }, [session]);

  const logout = useCallback(() => {
    tokenRef.current = null;
    setSession(null);
  }, []);

  useEffect(() => {
    configureAuthCallbacks(
      () => tokenRef.current,
      () => {
        tokenRef.current = null;
        setSession(null);
      },
    );
  }, []);

  const loginDev = useCallback(
    async (username: string, role: "PLANNER" | "ADMIN") => {
      const resp = await issueDevToken(username, role);
      const next: AuthSession = {
        token: resp.token,
        username: resp.username,
        role: resp.role,
        expiresInSeconds: resp.expiresInSeconds,
      };
      tokenRef.current = next.token;
      setSession(next);
      return next;
    },
    [],
  );

  const setManualSession = useCallback((next: AuthSession | null) => {
    tokenRef.current = next?.token ?? null;
    setSession(next);
  }, []);

  return (
    <AuthContext.Provider
      value={{ session, loginDev, setManualSession, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const { session } = useAuth();
  const location = useLocation();
  if (!session) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return <>{children}</>;
}
