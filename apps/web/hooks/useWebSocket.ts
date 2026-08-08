"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { WS_BASE, getAccessToken } from "@/lib/api";

export type SocketState = "connecting" | "open" | "closed" | "error";

interface Options<T> {
  onMessage?: (frame: T) => void;
  enabled?: boolean;
  /** Reconnect base delay in ms; grows exponentially with jitter. */
  retryBase?: number;
}

/**
 * Auto-reconnecting WebSocket.
 *
 * The live feed is push-only — nothing in this app polls the message endpoint.
 * The access token rides in the query string because browsers cannot set
 * headers on a WebSocket handshake.
 */
export function useWebSocket<T = unknown>(
  path: string | null,
  { onMessage, enabled = true, retryBase = 1000 }: Options<T> = {},
): { state: SocketState; lastFrame: T | null; reconnect: () => void } {
  const [state, setState] = useState<SocketState>("closed");
  const [lastFrame, setLastFrame] = useState<T | null>(null);

  const socketRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attemptsRef = useRef(0);
  const handlerRef = useRef(onMessage);
  handlerRef.current = onMessage;
  const closedByUs = useRef(false);

  const connect = useCallback(() => {
    if (!path || !enabled) return;
    const token = getAccessToken();
    if (!token) {
      // Wait for the session bootstrap; the effect re-runs when it lands.
      setState("closed");
      return;
    }

    closedByUs.current = false;
    setState("connecting");

    const url = `${WS_BASE}${path}${path.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}`;
    const socket = new WebSocket(url);
    socketRef.current = socket;

    socket.onopen = () => {
      attemptsRef.current = 0;
      setState("open");
    };

    socket.onmessage = (event) => {
      try {
        const frame = JSON.parse(event.data as string) as T & { type?: string };
        if (frame?.type === "heartbeat") return;
        setLastFrame(frame);
        handlerRef.current?.(frame);
      } catch {
        /* ignore malformed frames rather than tearing down the socket */
      }
    };

    socket.onerror = () => setState("error");

    socket.onclose = () => {
      socketRef.current = null;
      if (closedByUs.current || !enabled) {
        setState("closed");
        return;
      }
      setState("closed");
      attemptsRef.current += 1;
      const delay = Math.min(
        30_000,
        retryBase * 2 ** Math.min(attemptsRef.current, 5) * (0.7 + Math.random() * 0.6),
      );
      timerRef.current = setTimeout(connect, delay);
    };
  }, [path, enabled, retryBase]);

  useEffect(() => {
    connect();
    return () => {
      closedByUs.current = true;
      if (timerRef.current) clearTimeout(timerRef.current);
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, [connect]);

  const reconnect = useCallback(() => {
    attemptsRef.current = 0;
    socketRef.current?.close();
    connect();
  }, [connect]);

  return { state, lastFrame, reconnect };
}
