"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api";

interface QueryState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

interface QueryOptions {
  /** Poll interval in ms. Use only where WebSockets are not available. */
  refreshInterval?: number;
  enabled?: boolean;
}

/**
 * Minimal data hook: no cache library, no waterfall of providers.
 * Live data arrives over WebSockets, so polling is the exception, not the rule.
 */
export function useQuery<T>(
  key: string,
  fetcher: () => Promise<T>,
  options: QueryOptions = {},
): QueryState<T> & { refetch: () => Promise<void> } {
  const { refreshInterval, enabled = true } = options;
  const [state, setState] = useState<QueryState<T>>({
    data: null,
    error: null,
    loading: enabled,
  });

  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = useCallback(async () => {
    if (!enabled) return;
    try {
      const result = await fetcherRef.current();
      if (mounted.current) setState({ data: result, error: null, loading: false });
    } catch (error) {
      if (!mounted.current) return;
      const message =
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : "Request failed";
      setState((previous) => ({ ...previous, error: message, loading: false }));
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) {
      setState({ data: null, error: null, loading: false });
      return;
    }
    setState((previous) => ({ ...previous, loading: previous.data === null }));
    void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);

  useEffect(() => {
    if (!refreshInterval || !enabled) return;
    const timer = setInterval(() => void run(), refreshInterval);
    return () => clearInterval(timer);
  }, [refreshInterval, enabled, run]);

  return { ...state, refetch: run };
}

/** Wraps a mutating call with pending/error state and a success callback. */
export function useMutation<TArgs extends unknown[], TResult>(
  action: (...args: TArgs) => Promise<TResult>,
): {
  run: (...args: TArgs) => Promise<TResult | null>;
  pending: boolean;
  error: string | null;
  clearError: () => void;
} {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(
    async (...args: TArgs) => {
      setPending(true);
      setError(null);
      try {
        return await action(...args);
      } catch (caught) {
        setError(
          caught instanceof ApiError
            ? caught.message
            : caught instanceof Error
              ? caught.message
              : "Something went wrong",
        );
        return null;
      } finally {
        setPending(false);
      }
    },
    [action],
  );

  return { run, pending, error, clearError: () => setError(null) };
}
