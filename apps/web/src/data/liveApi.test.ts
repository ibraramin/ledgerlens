import { describe, expect, it } from "vitest";
import { createLiveApi } from "./liveApi";
import { qs } from "../api/client";

describe("liveApi", () => {
  it("builds document URL helpers from endpoint paths", () => {
    const api = createLiveApi();
    expect(api.documentFileUrl("doc-1")).toBe("/api/v1/documents/doc-1/file");
    expect(api.pageImageUrl("doc-1", 2)).toBe("/api/v1/documents/doc-1/pages/2/image");
    expect(api.pageImageUrl("doc-1", 2, 150)).toBe(
      "/api/v1/documents/doc-1/pages/2/image?dpi=150",
    );
  });

  it("rejects resetDemo in live mode", async () => {
    const api = createLiveApi();
    await expect(api.resetDemo()).rejects.toThrow(
      "Reset is only available in demo mode",
    );
  });

  it("serializes query params without empty values", () => {
    expect(qs(undefined)).toBe("");
    expect(qs({})).toBe("");
    expect(
      qs({
        status: "completed",
        needs_review: true,
        limit: 20,
        offset: 0,
        supplier: "",
        cursor: null,
        batch_id: undefined,
      }),
    ).toBe("?status=completed&needs_review=true&limit=20&offset=0");
  });
});
