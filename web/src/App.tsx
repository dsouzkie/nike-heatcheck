import { useMemo } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { createHeatCheckQueryClient } from "./api/client";
import {
  AuthProvider,
  RequireAuth,
  type AuthSession,
} from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { AboutPage } from "./pages/AboutPage";
import { CaseStudyPage } from "./pages/CaseStudyPage";
import { FamilyDetailPage } from "./pages/FamilyDetailPage";
import { LoginPage } from "./pages/LoginPage";
import { ModelHealthPage } from "./pages/ModelHealthPage";
import { WatchlistPage } from "./pages/WatchlistPage";

export function AppRoutes() {
  return (
    <Layout>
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
