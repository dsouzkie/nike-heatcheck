import { lazy, Suspense, useMemo } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { createHeatCheckQueryClient } from "./api/client";
import {
  AuthProvider,
  RequireAuth,
  type AuthSession,
} from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { Skeleton } from "./components/States";
import { AboutPage } from "./pages/AboutPage";
import { LoginPage } from "./pages/LoginPage";
import { ModelHealthPage } from "./pages/ModelHealthPage";
import { WatchlistPage } from "./pages/WatchlistPage";

// Route-level code splitting for heavy chart routes (Recharts)
const FamilyDetailPage = lazy(() =>
  import("./pages/FamilyDetailPage").then((m) => ({
    default: m.FamilyDetailPage,
  })),
);
const CaseStudyPage = lazy(() =>
  import("./pages/CaseStudyPage").then((m) => ({ default: m.CaseStudyPage })),
);

export function AppRoutes() {
  return (
    <Layout>
      <Suspense fallback={<Skeleton rows={8} />}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/"
            element={
              <RequireAuth>
                <WatchlistPage />
              </RequireAuth>
            }
          />
          <Route
            path="/families/:id"
            element={
              <RequireAuth>
                <FamilyDetailPage />
              </RequireAuth>
            }
          />
          <Route
            path="/model"
            element={
              <RequireAuth>
                <ModelHealthPage />
              </RequireAuth>
            }
          />
          <Route path="/case-study" element={<CaseStudyPage />} />
          <Route path="/about" element={<AboutPage />} />
        </Routes>
      </Suspense>
    </Layout>
  );
}

export function App({
  initialSession = null,
}: {
  initialSession?: AuthSession | null;
}) {
  const queryClient = useMemo(() => createHeatCheckQueryClient(), []);
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider initialSession={initialSession}>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export default App;
