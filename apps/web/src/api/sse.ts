import { useEffect, useRef, useState } from "react";
import { getStoredAuth } from "../auth/tokenStore";
import { apiUrl, qs } from "./client";

export interface DocumentEventPayload {
  type: string;
  document_id?: string;
  status?: string;
  stage?: string;
  progress?: number;
  error_code?: string;
  [k: string]: unknown;
}

export interface DocumentEventHandlers {
  onEvent: (event: DocumentEventPayload) => void;
}

export interface DocumentEventsOptions {
  documentId?: string;
  enabled?: boolean;
}

export interface DocumentEventsState {
  connected: boolean;
  error: string | null;
}

export interface SseMessage {
  event: string;
  data: string;
  id: string | null;
}

/**
 * Incremental SSE block parser. Feed decoded text chunks; returns complete
 * messages (one per blank-line-terminated block) plus any remaining buffer.
 */
export function parseSseBuffer(buffer: string): {
  messages: SseMessage[];
  rest: string;
} {
  const messages: SseMessage[] = [];
  const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    if (!block.trim()) continue;
    let event = "message";
    let id: string | null = null;
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) continue; // comment / keepalive
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "event") event = value || "message";
      else if (field === "data") dataLines.push(value);
      else if (field === "id") id = value;
    }
    if (dataLines.length === 0) continue;
    messages.push({ event, data: dataLines.join("\n"), id });
  }
  return { messages, rest };
}

const RETRY_DELAYS_MS = [1000, 2000, 5000] as const;

/**
 * Subscribe to the backend SSE document event stream.
 *
 * Uses fetch + ReadableStream (so the Bearer header and VITE_API_BASE work like
 * every other API call). Reconnects with 1s / 2s / 5s backoff; on persistent
 * failure reports `error` and `connected=false` so pages can fall back to polling.
 */
export function useDocumentEvents(
  handlers: DocumentEventHandlers,
  options: DocumentEventsOptions = {},
): DocumentEventsState {
  const { documentId, enabled = true } = options;
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  useEffect(() => {
    if (!enabled) {
      setConnected(false);
      setError(null);
      return;
    }

    let disposed = false;
    let controller: AbortController | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    const scheduleReconnect = (message: string | null) => {
      if (disposed) return;
      setConnected(false);
      if (message) setError(message);
      const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
      attempt += 1;
      timer = setTimeout(() => {
        timer = null;
        void connect();
      }, delay);
    };

    const handleMessage = (message: SseMessage) => {
      if (message.event === "connected") {
        attempt = 0;
        setConnected(true);
        setError(null);
        return;
      }
      if (message.event === "error") {
        setError("Live updates are unavailable. Falling back to status checks.");
        return;
      }
      let payload: DocumentEventPayload;
      try {
        const parsed: unknown = JSON.parse(message.data);
        if (typeof parsed !== "object" || parsed === null) return;
        payload = { ...(parsed as Record<string, unknown>) } as DocumentEventPayload;
      } catch {
        return;
      }
      if (typeof payload.type !== "string" || !payload.type) {
        payload.type = message.event;
      }
      if (documentId && payload.document_id && payload.document_id !== documentId) {
        return;
      }
      handlersRef.current.onEvent(payload);
    };

    const connect = async () => {
      if (disposed) return;
      controller = new AbortController();
      const url = apiUrl(
        `/api/v1/events/stream${qs({ document_id: documentId ?? undefined })}`,
      );
      try {
        const auth = getStoredAuth();
        const headers: Record<string, string> = { Accept: "text/event-stream" };
        if (auth?.token) headers.Authorization = `Bearer ${auth.token}`;
        const response = await fetch(url, {
          headers,
          signal: controller.signal,
        });
        if (!response.ok) {
          scheduleReconnect(`Live updates failed (HTTP ${response.status}).`);
          return;
        }
        if (!response.body) {
          scheduleReconnect("Live updates are not supported by this browser.");
          return;
        }
        setConnected(true);
        setError(null);
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const { messages, rest } = parseSseBuffer(buffer);
          buffer = rest;
          for (const message of messages) {
            if (disposed) break;
            handleMessage(message);
          }
          // A lone comment-only buffer can be dropped once processed.
          if (buffer.length > 65_536) buffer = "";
        }
        if (!disposed) {
          scheduleReconnect("Live updates disconnected. Reconnecting…");
        }
      } catch (err) {
        if (disposed) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof Error && err.name === "AbortError") return;
        scheduleReconnect(
          "Live updates are unavailable. Falling back to status checks.",
        );
      }
    };

    void connect();

    return () => {
      disposed = true;
      if (timer !== null) clearTimeout(timer);
      controller?.abort();
    };
  }, [documentId, enabled]);

  return { connected, error };
}
