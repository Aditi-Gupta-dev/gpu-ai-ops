import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { DashboardOverview, EngineStatus } from '../types/api';
import { apiFetch } from '../utils/apiClient';
import { useAuth } from './AuthContext';

interface LiveOpsContextValue {
  overview: DashboardOverview | null;
  wsConnected: boolean;
  lastUpdatedAt: number;
  refreshOverview: () => Promise<void>;
  controlEngine: (
    action: 'pause' | 'resume' | 'set_speed' | 'step_once' | 'reset_replay',
    speedMultiplier?: number
  ) => Promise<void>;
}

const LiveOpsContext = createContext<LiveOpsContextValue | null>(null);

export const LiveOpsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, accessToken } = useAuth();
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<number>(0);
  const wsRef = useRef<WebSocket | null>(null);

  const refreshOverview = useCallback(async () => {
    if (!accessToken) return;
    const data = await apiFetch<DashboardOverview>('/api/dashboard/overview');
    setOverview(data);
    setLastUpdatedAt(Date.now());
  }, [accessToken]);

  useEffect(() => {
    if (!user || !accessToken) {
      setOverview(null);
      setWsConnected(false);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      return;
    }

    refreshOverview().catch(() => {});

    let closedByCleanup = false;
    let reconnectTimer: number | undefined;

    const connectWs = () => {
      if (closedByCleanup) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/api/ws/live?token=${encodeURIComponent(accessToken)}`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        setWsConnected(true);
      };

      ws.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data);
          if (parsed?.overview) {
            setOverview(parsed.overview as DashboardOverview);
            setLastUpdatedAt(Date.now());
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        setWsConnected(false);
        if (!closedByCleanup) {
          reconnectTimer = window.setTimeout(connectWs, 3000);
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connectWs();

    return () => {
      closedByCleanup = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [user, accessToken, refreshOverview]);

  const controlEngine = async (
    action: 'pause' | 'resume' | 'set_speed' | 'step_once' | 'reset_replay',
    speedMultiplier?: number
  ) => {
    const status = await apiFetch<EngineStatus>('/api/engine/control', {
      method: 'POST',
      body: JSON.stringify({ action, speed_multiplier: speedMultiplier }),
    });
    setOverview((prev) =>
      prev ? { ...prev, engine: status, cluster_health_score: status.fleet_health_score } : prev
    );
    await refreshOverview();
  };

  return (
    <LiveOpsContext.Provider
      value={{ overview, wsConnected, lastUpdatedAt, refreshOverview, controlEngine }}
    >
      {children}
    </LiveOpsContext.Provider>
  );
};

export function useLiveOps(): LiveOpsContextValue {
  const ctx = useContext(LiveOpsContext);
  if (!ctx) throw new Error('useLiveOps must be used inside LiveOpsProvider');
  return ctx;
}
