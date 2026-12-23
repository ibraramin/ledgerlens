import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { IS_DEMO } from "../data/mode";
import {
  ensureAccessToken,
  loginRequest,
  logoutRequest,
} from "./session";
import {
  AUTH_STORAGE_EVENT,
  AUTH_STORAGE_KEY,
  clearStoredAuth,
  createStubAuth,
  getStoredAuth,
  readRawAuth,
  type StoredAuth,
} from "./tokenStore";

export interface AuthUser {
  email: string;
  name: string;
  role: string | null;
  isStub: boolean;
}

export interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  /** True in offline demo mode (local stub session, not a security boundary). */
  isStub: boolean;
  login(email: string, password: string): Promise<void>;
  logout(): void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function toUser(auth: StoredAuth | null): AuthUser | null {
  if (!auth) return null;
  return {
    email: auth.email,
    name: auth.name,
    role: auth.role ?? null,
    isStub: auth.token.startsWith("stub."),
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<StoredAuth | null>(() => getStoredAuth());

  // Keep tabs + axios-free client refresh events in sync, and refresh expired sessions.
  useEffect(() => {
    const sync = () => {
      setAuth(getStoredAuth());
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === AUTH_STORAGE_KEY) sync();
    };
    const onVisible = () => {
      if (document.visibilityState === "hidden") return;
      const raw = readRawAuth();
      if (raw && raw.expiresAt <= Date.now() && raw.refreshToken) {
        void ensureAccessToken().then(() => sync());
      } else {
        sync();
      }
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener(AUTH_STORAGE_EVENT, sync);
    window.addEventListener("focus", onVisible);
    document.addEventListener("visibilitychange", onVisible);
    if (!IS_DEMO) onVisible();
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener(AUTH_STORAGE_EVENT, sync);
      window.removeEventListener("focus", onVisible);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  // Proactively refresh shortly before the access token expires (live mode only).
  useEffect(() => {
    if (IS_DEMO || !auth?.expiresAt || !auth.refreshToken) return;
    const delay = Math.max(5_000, auth.expiresAt - Date.now() - 60_000);
    const timer = window.setTimeout(() => {
      void ensureAccessToken().then(() => setAuth(getStoredAuth()));
    }, delay);
    return () => window.clearTimeout(timer);
  }, [auth]);

  const login = useCallback(async (email: string, password: string) => {
    if (!email.trim()) throw new Error("Enter your email address");
    if (!password) throw new Error("Enter your password");
    if (IS_DEMO) {
      setAuth(createStubAuth(email, password));
      return;
    }
    const stored = await loginRequest(email, password);
    setAuth(stored);
  }, []);

  const logout = useCallback(() => {
    if (!IS_DEMO) {
      logoutRequest();
    } else {
      clearStoredAuth();
    }
    setAuth(null);
  }, []);

  const value = useMemo<AuthContextValue>(() => {
    const user = toUser(auth);
    return {
      user,
      token: auth?.token ?? null,
      isAuthenticated: Boolean(auth),
      isStub: Boolean(auth?.token.startsWith("stub.")),
      login,
      logout,
    };
  }, [auth, login, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}

/** React Router layout route: renders `<Outlet/>` when signed in, else redirects to /login. */
export function RequireAuth() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }
  return <Outlet />;
}
