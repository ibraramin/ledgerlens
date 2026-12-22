import { beforeEach, describe, expect, it } from "vitest";
import {
  AUTH_STORAGE_KEY,
  AUTH_TTL_MS,
  clearStoredAuth,
  createStubAuth,
  getStoredAuth,
  isExpired,
  readRawAuth,
  setStoredAuth,
} from "./tokenStore";

describe("tokenStore", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("stores and reads a valid session", () => {
    const before = Date.now();
    setStoredAuth({
      token: "stub.abc",
      email: "analyst@example.com",
      name: "Analyst",
    });
    const stored = getStoredAuth();
    expect(stored).not.toBeNull();
    expect(stored?.token).toBe("stub.abc");
    expect(stored?.email).toBe("analyst@example.com");
    expect(stored?.name).toBe("Analyst");
    expect(stored?.expiresAt).toBeGreaterThanOrEqual(before + AUTH_TTL_MS - 1000);
    expect(stored?.expiresAt).toBeLessThanOrEqual(Date.now() + AUTH_TTL_MS + 1000);
    const raw = window.localStorage.getItem(AUTH_STORAGE_KEY);
    expect(raw).toContain("stub.abc");
  });

  it("treats expired sessions as absent and detects expiry", () => {
    setStoredAuth({
      token: "stub.old",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() - 1000,
    });
    expect(isExpired()).toBe(true);
    expect(getStoredAuth()).toBeNull();
    // Raw record is still readable so the provider can clear it.
    expect(readRawAuth()?.token).toBe("stub.old");

    const live = { expiresAt: Date.now() + 60_000 };
    expect(isExpired(live)).toBe(false);
    expect(isExpired({ expiresAt: Date.now() - 1 })).toBe(true);
    expect(isExpired(null)).toBe(true);
  });

  it("clears stored auth", () => {
    setStoredAuth({ token: "stub.x", email: "x@y.z", name: "X" });
    expect(getStoredAuth()).not.toBeNull();
    clearStoredAuth();
    expect(getStoredAuth()).toBeNull();
    expect(readRawAuth()).toBeNull();
    expect(window.localStorage.getItem(AUTH_STORAGE_KEY)).toBeNull();
  });

  it("ignores corrupt stored values", () => {
    window.localStorage.setItem(AUTH_STORAGE_KEY, "not json");
    expect(getStoredAuth()).toBeNull();
    window.localStorage.setItem(
      AUTH_STORAGE_KEY,
      JSON.stringify({ token: "", email: "a@b.c", name: "A", expiresAt: Date.now() + 1000 }),
    );
    expect(getStoredAuth()).toBeNull();
  });

  it("creates a documented P5 stub session", () => {
    const auth = createStubAuth("  Jane.Doe@Example.com ", "password123");
    expect(auth.token.startsWith("stub.")).toBe(true);
    expect(auth.token.length).toBeGreaterThan(5);
    expect(auth.email).toBe("jane.doe@example.com");
    expect(auth.name).toBe("Jane Doe");
    expect(isExpired(auth)).toBe(false);
    expect(getStoredAuth()?.token).toBe(auth.token);
  });
});
