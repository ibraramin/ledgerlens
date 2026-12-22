import { lazy, Suspense, useState } from "react";
import {
  BrowserRouter,
  HashRouter,
  Route,
  Routes,
} from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ToastProvider } from "./components/ui/Toast";
import { AppShell } from "./components/layout/AppShell";
import { AuthProvider, RequireAuth } from "./auth/AuthContext";
import { ApiProvider } from "./data/DataContext";
import { IS_DEMO } from "./data/mode";
import { ApiError } from "./lib/api-error";

const LoginPage = lazy(() => import("./pages/LoginPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const UploadPage = lazy(() => import("./pages/UploadPage"));
const DocumentsPage = lazy(() => import("./pages/DocumentsPage"));
const DocumentDetailPage = lazy(() => import("./pages/DocumentDetailPage"));
const ReviewQueuePage = lazy(() => import("./pages/ReviewQueuePage"));
const SearchPage = lazy(() => import("./pages/SearchPage"));
const ReconcilePage = lazy(() => import("./pages/ReconcilePage"));
const JobsPage = lazy(() => import("./pages/JobsPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const NotFoundPage = lazy(() => import("./pages/NotFoundPage"));

/** Retry once only for network failures (status 0) and 5xx server errors. */
function shouldRetry(failureCount: number, error: unknown): boolean {
  if (failureCount >= 1) return false;
  if (error instanceof ApiError) {
    return error.status === 0 || error.status >= 500;
  }
  // Non-API errors (e.g. a TypeError from a failed fetch) are retried once.
  return true;
}

function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: shouldRetry,
        staleTime: 10_000,
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  });
}

function LoadingFallback() {
  return (
    <div role="status" aria-live="polite" className="p-6 text-sm opacity-70">
      Loading…
    </div>
  );
}

export default function App() {
  const [queryClient] = useState(createQueryClient);
  const Router = IS_DEMO ? HashRouter : BrowserRouter;

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <AuthProvider>
            <ApiProvider>
              <Router>
                <Suspense fallback={<LoadingFallback />}>
                  <Routes>
                    <Route path="/login" element={<LoginPage />} />
                    <Route element={<RequireAuth />}>
                      <Route element={<AppShell />}>
                        <Route index element={<DashboardPage />} />
                        <Route path="upload" element={<UploadPage />} />
                        <Route path="documents" element={<DocumentsPage />} />
                        <Route
                          path="documents/:documentId"
                          element={<DocumentDetailPage />}
                        />
                        <Route path="review" element={<ReviewQueuePage />} />
                        <Route path="search" element={<SearchPage />} />
                        <Route path="reconcile" element={<ReconcilePage />} />
                        <Route path="jobs" element={<JobsPage />} />
                        <Route path="settings" element={<SettingsPage />} />
                        <Route path="*" element={<NotFoundPage />} />
                      </Route>
                    </Route>
                  </Routes>
                </Suspense>
              </Router>
            </ApiProvider>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
