import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseSseBuffer, useDocumentEvents } from "./sse";
import { authorizedFetch } from "./client";

vi.mock("./client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./client")>();
  return { ...actual, authorizedFetch: vi.fn() };
});

const mockedFetch = vi.mocked(authorizedFetch);

beforeEach(() => {
  mockedFetch.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("parseSseBuffer", () => {
  it("parses event/data/id blocks and keeps partial trailing data", () => {
    const input =
      ": keepalive\n\n" +
      "event: document.progress\nid: 42\ndata: {\"type\":\"document.progress\"}\n\n" +
      "event: connected\ndata: {}\n\n" +
      "event: document.completed\ndata: {\"a\":1";
    const first = parseSseBuffer(input);
    expect(first.messages).toEqual([
      { event: "document.progress", id: "42", data: '{"type":"document.progress"}' },
      { event: "connected", id: null, data: "{}" },
    ]);
    expect(first.rest).toBe('event: document.completed\ndata: {"a":1');
    const rest = parseSseBuffer(`${first.rest}}\n\n`);
    expect(rest.messages).toEqual([
      { event: "document.completed", id: null, data: '{"a":1}' },
    ]);
    expect(rest.rest).toBe("");
  });

  it("handles CRLF, multi-line data and drops blocks without data", () => {
    const normalized = "event: note\r\ndata: line1\r\ndata: line2\r\n\r\nevent: ping\r\n\r\n";
    const parsed = parseSseBuffer(normalized);
    expect(parsed.messages).toEqual([{ event: "note", id: null, data: "line1\nline2" }]);
  });
});

describe("useDocumentEvents reconnect", () => {
  it("reports an error and retries with backoff when the stream cannot connect", async () => {
    vi.useFakeTimers();
    mockedFetch.mockRejectedValue(new Error("offline"));
    const { result, unmount } = renderHook(
      () => useDocumentEvents({ onEvent: vi.fn() }, { documentId: "doc-1" }),
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(mockedFetch).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(result.current.connected).toBe(false);
    expect(result.current.error).toMatch(/Live updates are unavailable/);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(mockedFetch).toHaveBeenCalledTimes(2);
    unmount();
  });

  it("marks connected on the connected event, delivers document events, and ignores other docs", async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'event: connected\ndata: {}\n\n' +
              'event: document.progress\ndata: {"type":"document.progress","document_id":"doc-1","progress":40}\n\n' +
              'event: document.progress\ndata: {"type":"document.progress","document_id":"other","progress":99}\n\n',
          ),
        );
      },
    });
    mockedFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      body: stream,
    } as unknown as Response);
    const onEvent = vi.fn();
    const { result, unmount } = renderHook(
      () => useDocumentEvents({ onEvent }, { documentId: "doc-1" }),
    );
    await waitFor(() => expect(result.current.connected).toBe(true));
    await waitFor(() => expect(onEvent).toHaveBeenCalledTimes(1));
    expect(onEvent.mock.calls[0][0]).toMatchObject({
      type: "document.progress",
      document_id: "doc-1",
      progress: 40,
    });
    unmount();
  });
});
