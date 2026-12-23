import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  ensureAccessToken,
  loginRequest,
  logoutRequest,
  refreshAccessToken,
} from "./session";
import {
  clearStoredAuth,
  getStoredAuth,
  readRawAuth,
  setStoredAuth,
} from "./tokenStore";

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

const pair = (access: string, refresh: string, expiresIn = 900) => ({
  access_token: access,
  refresh_token: refresh,
  token_type: "bearer",
  expires_in: expiresIn,
  refresh_expires_in: 604800,
  user: {
    id: "user-1",
    email: "admin@ledgerlens.local",
    display_name: "Ada Admin",
    role: "admin",
  },
});

const fetchMock = vi.fn();

beforeEach(() => {
  window.localStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

describe("live session", () => {
  it("logs in, stores tokens + expiry, and surfaces server errors", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(pair("access-1", "refresh-1")));
    const stored = await loginRequest("  Admin@LedgerLens.local ", "hunter2");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/login",
      expect.objectContaining({ method: "POST" }),
    );
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    expect(body).toEqual({ email: "Admin@LedgerLens.local", password: "hunter2" });
    expect(stored.token).toBe("access-1");
    expect(stored.refreshToken).toBe("refresh-1");
    expect(stored.name).toBe("Ada Admin");
    expect(stored.role).toBe("admin");
    expect(stored.userId).toBe("user-1");
    expect(stored.expiresAt).toBeGreaterThan(Date.now() + 800_000);
    expect(getStoredAuth()?.token).toBe("access-1");

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error: { code: "INVALID_CREDENTIALS", message: "Invalid email or password" } }, 401),
    );
    await expect(loginRequest("a@b.c", "wrong")).rejects.toThrow("Invalid email or password");
  });

  it("refreshes expired access tokens and stores the rotated pair", async () => {
    setStoredAuth({
      token: "old-access",
      refreshToken: "old-refresh",
      email: "admin@ledgerlens.local",
      name: "Ada",
      expiresAt: Date.now() - 1000,
    });
    fetchMock.mockResolvedValueOnce(jsonResponse(pair("new-access", "new-refresh")));
    const token = await ensureAccessToken();
    expect(token).toBe("new-access");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toBe("/api/v1/auth/refresh");
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    expect(body).toEqual({ refresh_token: "old-refresh" });
    expect(getStoredAuth()?.token).toBe("new-access");
    expect(getStoredAuth()?.refreshToken).toBe("new-refresh");
  });

  it("returns the valid stored token without calling fetch", async () => {
    setStoredAuth({
      token: "still-valid",
      refreshToken: "refresh-1",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() + 60_000,
    });
    expect(await ensureAccessToken()).toBe("still-valid");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shares one refresh call across concurrent 401s (single-flight)", async () => {
    setStoredAuth({
      token: "old-access",
      refreshToken: "old-refresh",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() - 1000,
    });
    let resolveFetch: (value: Response) => void = () => undefined;
    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    );
    const first = refreshAccessToken();
    const second = refreshAccessToken();
    resolveFetch(jsonResponse(pair("new-access", "new-refresh")));
    const [a, b] = await Promise.all([first, second]);
    expect(a).toBe("new-access");
    expect(b).toBe("new-access");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not wipe a session another tab rotated concurrently", async () => {
    setStoredAuth({
      token: "old-access",
      refreshToken: "old-refresh",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() - 1000,
    });
    fetchMock.mockImplementationOnce(async () => {
      // Another tab completed rotation and stored the winner pair before our 401 lands.
      setStoredAuth({
        token: "winner-access",
        refreshToken: "winner-refresh",
        email: "a@b.c",
        name: "A",
        expiresAt: Date.now() + 60_000,
      });
      return jsonResponse({ error: { message: "already used" } }, 401);
    });
    expect(await refreshAccessToken()).toBe("winner-access");
    expect(getStoredAuth()?.token).toBe("winner-access");
    expect(getStoredAuth()?.refreshToken).toBe("winner-refresh");
  });

  it("clears the session when refresh fails", async () => {
    setStoredAuth({
      token: "old-access",
      refreshToken: "stale-refresh",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() - 1000,
    });
    fetchMock.mockResolvedValueOnce(jsonResponse({ error: { message: "bad" } }, 401));
    expect(await ensureAccessToken()).toBeNull();
    expect(readRawAuth()).toBeNull();
    expect(getStoredAuth()).toBeNull();
  });

  it("logout revokes server-side and clears storage synchronously", async () => {
    setStoredAuth({
      token: "access-x",
      refreshToken: "refresh-x",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() + 60_000,
    });
    fetchMock.mockResolvedValueOnce(jsonResponse(null, 204));
    logoutRequest();
    expect(readRawAuth()).toBeNull();
    expect(getStoredAuth()).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/auth/logout");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer access-x");
    expect(JSON.parse(String(init.body))).toEqual({ refresh_token: "refresh-x" });
    clearStoredAuth();
  });
});
