import { beforeEach, describe, expect, it, vi } from "vitest";
import { authorizedFetch } from "./client";
import { fetchAssetUrl } from "./endpoints";
import { setStoredAuth } from "../auth/tokenStore";

function response(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers),
    json: async () => body,
    text: async () => JSON.stringify(body),
    blob: async () => new Blob(["asset-bytes"]),
  } as unknown as Response;
}

const pair = {
  access_token: "new-access",
  refresh_token: "new-refresh",
  token_type: "bearer",
  expires_in: 900,
  refresh_expires_in: 604800,
  user: { id: "u1", email: "a@b.c", display_name: "A", role: "user" },
};

const fetchMock = vi.fn();

beforeEach(() => {
  window.localStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

describe("authorizedFetch", () => {
  it("attaches the bearer token and retries once after a 401 refresh", async () => {
    setStoredAuth({
      token: "old-access",
      refreshToken: "old-refresh",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() + 60_000,
    });
    fetchMock
      .mockResolvedValueOnce(response({ error: { code: "UNAUTHENTICATED" } }, 401))
      .mockResolvedValueOnce(response(pair))
      .mockResolvedValueOnce(response({ items: [] }));

    const result = await authorizedFetch("/api/v1/documents");
    expect(result.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const firstHeaders = fetchMock.mock.calls[0][1].headers as Headers;
    expect(firstHeaders.get("Authorization")).toBe("Bearer old-access");
    expect(String(fetchMock.mock.calls[1][0])).toBe("/api/v1/auth/refresh");
    const retryHeaders = fetchMock.mock.calls[2][1].headers as Headers;
    expect(retryHeaders.get("Authorization")).toBe("Bearer new-access");
  });

  it("returns the 401 without retrying when no refresh token is stored", async () => {
    setStoredAuth({
      token: "access-only",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() + 60_000,
    });
    fetchMock.mockResolvedValueOnce(response({ error: { code: "UNAUTHENTICATED" } }, 401));
    const result = await authorizedFetch("/api/v1/documents");
    expect(result.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("fetchAssetUrl", () => {
  it("fetches protected assets with the Authorization header and never puts tokens in the URL", async () => {
    setStoredAuth({
      token: "asset-access-token",
      email: "a@b.c",
      name: "A",
      expiresAt: Date.now() + 60_000,
    });
    const createObjectURL = vi.fn(() => "blob:ledgerlens-asset-1");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL }));
    fetchMock.mockResolvedValueOnce(
      response(null, 200, { "Content-Disposition": 'attachment; filename="invoice.pdf"' }),
    );
    const first = await fetchAssetUrl("/api/v1/documents/doc-1/file");
    expect(first).toBe("blob:ledgerlens-asset-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/documents/doc-1/file");
    expect(url).not.toContain("token");
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer asset-access-token");
    // Cached per URL: a second call reuses the blob URL without another request.
    expect(await fetchAssetUrl("/api/v1/documents/doc-1/file")).toBe(
      "blob:ledgerlens-asset-1",
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
    // blob:/data: URLs pass through unchanged (already renderable).
    expect(await fetchAssetUrl("blob:already")).toBe("blob:already");
    expect(await fetchAssetUrl("data:image/png;base64,abc")).toBe("data:image/png;base64,abc");
  });
});
