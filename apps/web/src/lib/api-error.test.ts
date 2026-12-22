import { describe, expect, it } from "vitest";
import { ApiError, errorMessage, isApiError, parseErrorEnvelope } from "./api-error";

describe("parseErrorEnvelope", () => {
  it("parses the backend error envelope", () => {
    const err = parseErrorEnvelope(409, {
      error: {
        code: "OPEN_FINDINGS",
        message: "Document has 2 open blocking findings",
        details: { open_blocking: 2 },
        request_id: "abc123",
      },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toBeInstanceOf(Error);
    expect(isApiError(err)).toBe(true);
    expect(err.status).toBe(409);
    expect(err.code).toBe("OPEN_FINDINGS");
    expect(err.message).toBe("Document has 2 open blocking findings");
    expect(err.details).toEqual({ open_blocking: 2 });
    expect(err.requestId).toBe("abc123");
  });

  it("falls back to a plain HTTP message when the body is unusable", () => {
    const empty = parseErrorEnvelope(502, null);
    expect(empty.status).toBe(502);
    expect(empty.code).toBe("HTTP_ERROR");
    expect(empty.message).toBe("Request failed (HTTP 502)");
    expect(empty.requestId).toBeNull();
    expect(empty.details).toBeNull();

    expect(parseErrorEnvelope(500, { error: {} }).message).toBe(
      "Request failed (HTTP 500)",
    );
    expect(parseErrorEnvelope(404, "<html>not found</html>").message).toBe(
      "Request failed (HTTP 404)",
    );
  });

  it("uses a plain-text body as the message", () => {
    const err = parseErrorEnvelope(400, "batch_name is too long");
    expect(err.message).toBe("batch_name is too long");
    expect(err.code).toBe("HTTP_ERROR");
  });

  it("tolerates FastAPI raw detail bodies", () => {
    const err = parseErrorEnvelope(422, {
      detail: [{ loc: ["body", "files"], msg: "field required" }],
    });
    expect(err.code).toBe("VALIDATION_ERROR");
    expect(err.message).toContain("body.files");
    expect(err.message).toContain("field required");
  });
});

describe("errorMessage", () => {
  it("keeps ApiError and Error messages", () => {
    const apiErr = parseErrorEnvelope(409, {
      error: { code: "WRONG_STATE", message: "Document is queued", request_id: "r1" },
    });
    expect(errorMessage(apiErr)).toBe("Document is queued");
    expect(errorMessage(new Error("Network down"))).toBe("Network down");
    expect(errorMessage("plain string")).toBe("plain string");
  });

  it("has a safe fallback for unknown values", () => {
    expect(errorMessage(null)).toBe("Something went wrong. Try again.");
    expect(errorMessage({})).toBe("Something went wrong. Try again.");
    expect(errorMessage(new Error(""))).toBe("Something went wrong. Try again.");
  });

  it("reports aborted requests in plain language", () => {
    const abort = new Error("The operation was aborted.");
    abort.name = "AbortError";
    expect(errorMessage(abort)).toBe("The request was cancelled.");
  });
});
