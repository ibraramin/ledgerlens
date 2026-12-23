import { useCallback, useEffect, useState } from "react";
import type { LedgerApi } from "../data/DataContext";

export interface AssetUrlState {
  url: string;
  loading: boolean;
  error: boolean;
  retry: () => void;
}

/**
 * Resolve a protected asset URL (e.g. /api/v1/documents/{id}/file or a page
 * image) into a renderable URL. In live mode this fetches with the Bearer token
 * and returns a blob: URL so credentials never appear in URLs; in demo mode it
 * resolves the static snapshot URL.
 */
export function useAssetUrl(
  api: Pick<LedgerApi, "resolveAsset">,
  rawUrl: string,
): AssetUrlState {
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(Boolean(rawUrl));
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    if (!rawUrl) {
      setUrl("");
      setLoading(false);
      setError(false);
      return;
    }
    setLoading(true);
    setError(false);
    setUrl("");
    api
      .resolveAsset(rawUrl)
      .then((resolved) => {
        if (cancelled) return;
        if (!resolved) {
          setError(true);
          setLoading(false);
          return;
        }
        setUrl(resolved);
        setLoading(false);
      })
      .catch(() => {
        if (cancelled) return;
        setError(true);
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, rawUrl, attempt]);

  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  return { url, loading, error, retry };
}
