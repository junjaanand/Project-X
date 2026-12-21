"use client";

import { useEffect, useRef, useState } from "react";

import { getAccessToken, refreshAccessToken } from "@/core/auth/client";
import { StoreWsMessage } from "@/core/restaurant/types";

interface WsConfigResponse {
  publicWsUrl: string | null;
  backendPort: string;
  backendSecure: boolean;
}

let cachedWsConfig: WsConfigResponse | null = null;

async function resolveWsEndpoint(token: string, station?: string | null): Promise<string | null> {
  if (typeof window === "undefined") return null;

  if (!cachedWsConfig) {
    try {
      const res = await fetch("/api/ws-config");
      if (res.ok) {
        cachedWsConfig = (await res.json()) as WsConfigResponse;
      }
    } catch {
      // Fallback below
    }
  }

  let baseUrl: string;
  if (process.env.NEXT_PUBLIC_WS_URL) {
    baseUrl = process.env.NEXT_PUBLIC_WS_URL.replace(/\/+$/, "");
  } else if (cachedWsConfig?.publicWsUrl) {
    baseUrl = cachedWsConfig.publicWsUrl.replace(/\/+$/, "");
  } else {
    const port = cachedWsConfig?.backendPort ?? "8001";
    const secure =
      cachedWsConfig?.backendSecure || window.location.protocol === "https:";
    const proto = secure ? "wss:" : "ws:";
    const host = window.location.hostname || "127.0.0.1";
    baseUrl = `${proto}//${host}:${port}/api/v1/ws`;
  }

  const sep = baseUrl.includes("?") ? "&" : "?";
  const params = new URLSearchParams({ token });
  if (station && station !== "all") {
    params.set("station", station);
  }
  return `${baseUrl}${sep}${params.toString()}`;
}

export function useStoreWebSocket(params: {
  storeId: string | null;
  station?: string | null;
  enabled?: boolean;
  onEvent: (event: StoreWsMessage) => void;
}): { connected: boolean; lastEventAt: string | null } {
  const { storeId, station = null, enabled = true, onEvent } = params;
  const onEventRef = useRef(onEvent);
  const [connected, setConnected] = useState(false);
  const [lastEventAt, setLastEventAt] = useState<string | null>(null);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    if (!enabled || !storeId || typeof window === "undefined") {
      return;
    }

    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let pingTimer: ReturnType<typeof setInterval> | null = null;
    let attempt = 0;

    const connectSocket = async () => {
      if (disposed) return;

      let token = getAccessToken();
      if (!token) {
        const refreshed = await refreshAccessToken().catch(() => null);
        token = refreshed?.access_token ?? null;
      }
      if (!token || disposed) return;

      const url = await resolveWsEndpoint(token, station);
      if (!url || disposed) return;

      socket = new WebSocket(url);

      socket.onopen = () => {
        attempt = 0;
        if (!disposed) setConnected(true);
        if (pingTimer) clearInterval(pingTimer);
        pingTimer = setInterval(() => {
          if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send("ping");
          }
        }, 25_000);
      };

      socket.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(String(evt.data)) as StoreWsMessage;
          if (parsed.event_type === "pong") return;
          setLastEventAt(new Date().toISOString());
          onEventRef.current(parsed);
        } catch {
          // Ignore malformed WS frames
        }
      };

      socket.onclose = (closeEvt) => {
        if (pingTimer) {
          clearInterval(pingTimer);
          pingTimer = null;
        }
        if (disposed) return;
        setConnected(false);

        if (closeEvt.code === 4401) {
          void refreshAccessToken().catch(() => null);
        }
        attempt += 1;
        const delayMs = Math.min(8000, 600 * 2 ** Math.min(attempt, 4));
        reconnectTimer = setTimeout(() => {
          void connectSocket();
        }, delayMs);
      };

      socket.onerror = () => {
        socket?.close();
      };
    };

    void connectSocket();

    return () => {
      disposed = true;
      setConnected(false);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (pingTimer) clearInterval(pingTimer);
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [enabled, storeId, station]);

  return { connected, lastEventAt };
}
