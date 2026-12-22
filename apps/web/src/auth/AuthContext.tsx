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
import {
  AUTH_STORAGE_KEY,
  clearStoredAuth,
  createStubAuth,
  getStoredAuth,
  isExpired,
  type StoredAuth,
} from "./tokenStore";

export interface AuthUser {
  email: string;
  name: string;
  isStub: boolean;
}

export interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  /** P5 always issues a local-only stub session; Plan 6 swaps in real auth. */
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
    isStub: auth.token.startsWith("stub."),
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<StoredAuth | null>(() => getStoredAuth());

  // Clear expired sessions on mount and keep tabs in sync.
  useEffect(() => {
    if (auth && isExpired(auth)) {
      clearStoredAuth();
      setAuth(null);
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === AUTH_STORAGE_KEY) {
        setAuth(getStoredAuth());
      }
    };
    const onFocus = () => {
      const current = getStoredAuth();
      setAuth((prev) => {
        if (prev && !current) return null;
        if (!prev && current) return current;
        if (prev && current && prev.token !== current.token) return current;
        return prev;
      });
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener("focus", onFocus);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("focus", onFocus);
    };
  }, [auth]);

  const login = useCallback(async (email: string, password: string) => {
    if (!email.trim()) throw new Error("Enter your email address");
    if (!password) throw new Error("Enter your password");
    const stored = createStubAuth(email, password);
    setAuth(stored);
  }, []);

  const logout = useCallback(() => {
    clearStoredAuth();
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
