"use client";
import { useEffect, useRef, useCallback, useState } from "react";

type Tick = {
  symbol: string;
  exchange: string;
  price: number;
  bid?: number;
  ask?: number;
  volume?: number;
  timestamp: string;
};

type UseMarketFeedOptions = {
  symbols: string[];
  onTick?: (tick: Tick) => void;
  enabled?: boolean;
};

/**
 * useMarketFeed
 * Subscribes to the OmegaBot WebSocket market data feed.
 * No browser-generated prices; unavailable feeds stay unavailable.
 */
export function useMarketFeed({ symbols, onTick, enabled = true }: UseMarketFeedOptions) {
  const wsRef = useRef<WebSocket | null>(null);
  const callback = useRef(onTick);
  callback.current = onTick;
  const [connected, setConnected] = useState(false);
  const [prices, setPrices] = useState<Record<string, number>>({});
  const [sources, setSources] = useState<Record<string, string>>({});
  const symbolKey = [...new Set(symbols)].sort().join(",");
  useEffect(() => {
    if (!enabled || !symbolKey) return;
    let disposed = false;
    let retry: ReturnType<typeof setTimeout>;
    let socket: WebSocket;
    const timestamps: Record<string, number> = {};
    const expiry = setInterval(() => {
      const stale = Object.keys(timestamps).filter(s => Date.now() - timestamps[s] > 45_000);
      if (stale.length) {
        stale.forEach(s => delete timestamps[s]);
        setPrices(prev => Object.fromEntries(Object.entries(prev).filter(([s]) => !stale.includes(s))));
        setSources(prev => Object.fromEntries(Object.entries(prev).filter(([s]) => !stale.includes(s))));
      }
    }, 5000);
    function connect() {
      if (disposed) return;
      const apiBase = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
      const wsUrl = (process.env.NEXT_PUBLIC_WS_URL ?? apiBase.replace(/^http/, "ws")).replace(/^http/, "ws");
      socket = new WebSocket(wsUrl + "/api/v1/ws/market");
      wsRef.current = socket;
      socket.onopen = () => {
        if (disposed) return;
        setConnected(true);
        socket.send(JSON.stringify({ action: "subscribe", symbols: symbolKey.split(",") }));
      };
      socket.onmessage = event => {
        if (disposed) return;
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "tick" && Number.isFinite(msg.price) && msg.price > 0 &&
              ["live", "simulated"].includes(msg.source) && Date.now() - Date.parse(msg.timestamp) <= 45_000) {
            timestamps[msg.symbol] = Date.parse(msg.timestamp);
            setPrices(p => ({ ...p, [msg.symbol]: msg.price }));
            setSources(p => ({ ...p, [msg.symbol]: msg.source }));
            callback.current?.(msg as Tick);
          }
        } catch { /* ignore malformed packets */ }
      };
      socket.onerror = () => socket.close();
      socket.onclose = () => {
        if (disposed) return;
        setConnected(false);
        setPrices({});
        setSources({});
        retry = setTimeout(connect, 3000);
      };
    }
    connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      clearInterval(expiry);
      socket?.close();
      setConnected(false);
      setPrices({});
      setSources({});
    };
  }, [enabled, symbolKey]);
  const subscribe = useCallback((symbols: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(JSON.stringify({ action: "subscribe", symbols }));
  }, []);
  const unsubscribe = useCallback((symbols: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(JSON.stringify({ action: "unsubscribe", symbols }));
  }, []);
  return { prices, sources, connected, subscribe, unsubscribe };
}

/**
 * useBotFeed
 * Subscribes to live bot status and P&L updates.
 */
export function useBotFeed(enabled = true) {
  const wsRef = useRef<WebSocket | null>(null);
  const [botStatuses, setBotStatuses] = useState<Record<string, unknown>[]>([]);

  useEffect(() => {
    if (!enabled) return;

    const apiBase = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    const wsUrl = (process.env.NEXT_PUBLIC_WS_URL ?? apiBase.replace(/^http/, "ws")).replace(
      /^http/,
      "ws"
    );
    const wsPath = "/api/v1/ws/bots";

    try {
      const ws = new WebSocket(`${wsUrl}${wsPath}`);
      wsRef.current = ws;

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "bot_update") {
            setBotStatuses(msg.bots);
          }
        } catch {
          // ignore
        }
      };
    } catch {
      // WS unavailable
    }

    return () => wsRef.current?.close();
  }, [enabled]);

  return { botStatuses };
}
