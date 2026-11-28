import React from 'react';
import { getStatsEventsUrl } from '../api';
import type { SSEPipelineEvent } from '../types';
import { useAuth } from './AuthContext';

interface SSEContextValue {
  events: SSEPipelineEvent[];
  connected: boolean;
  lastHeartbeatAt: number | null;
  error: string | null;
  reconnect: () => void;
}

const SSEContext = React.createContext<SSEContextValue>({
  events: [],
  connected: false,
  lastHeartbeatAt: null,
  error: null,
  reconnect: () => {},
});

function parseEvent(raw: string): SSEPipelineEvent | null {
  try {
    const data = JSON.parse(raw) as Partial<SSEPipelineEvent>;
    if (!data || typeof data !== 'object') return null;
    return {
      id: String(data.id ?? ''),
      event: String(data.event ?? 'pipeline_event'),
      actor: String(data.actor ?? 'system'),
      entity_type: String(data.entity_type ?? 'issue'),
      entity_id: String(data.entity_id ?? ''),
      details: (data.details ?? {}) as Record<string, unknown>,
      timestamp: String(data.timestamp ?? new Date().toISOString()),
    };
  } catch {
    return null;
  }
}

export const SSEProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { ready, user } = useAuth();
  const [events, setEvents] = React.useState<SSEPipelineEvent[]>([]);
  const [connected, setConnected] = React.useState(false);
  const [lastHeartbeatAt, setLastHeartbeatAt] = React.useState<number | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [attempt, setAttempt] = React.useState(0);
  const sourceRef = React.useRef<EventSource | null>(null);
  const cursorRef = React.useRef<string | undefined>(undefined);
  const retryRef = React.useRef<number | null>(null);

  const reconnect = React.useCallback(() => {
    setAttempt((value) => value + 1);
  }, []);

  React.useEffect(() => {
    if (!ready || !user) {
      // No session (login gate) or session expired -> the stream must not be
      // opened/retried with stale credentials. The previous effect's cleanup
      // already closed the EventSource.
      sourceRef.current = null;
      cursorRef.current = undefined;
      setEvents([]);
      setConnected(false);
      setLastHeartbeatAt(null);
      setError(null);
      return;
    }
    let disposed = false;

    const connect = () => {
      if (disposed) return;
      sourceRef.current?.close();

      // EventSource cannot carry Authorization headers: authenticate through
      // the HttpOnly cookie issued at login (Threat Model T5/T7).
      const source = new EventSource(getStatsEventsUrl(cursorRef.current), {
        withCredentials: true,
      });
      sourceRef.current = source;

      source.onopen = () => {
        if (disposed) return;
        setConnected(true);
        setError(null);
      };

      source.addEventListener('pipeline_event', (raw) => {
        if (disposed) return;
        const message = raw as MessageEvent<string>;
        if (message.lastEventId) cursorRef.current = message.lastEventId;
        const event = parseEvent(message.data);
        if (!event) return;
        setConnected(true);
        setLastHeartbeatAt(Date.now());
        setEvents((current) => {
          if (event.id && current.some((item) => item.id === event.id)) return current;
          return [event, ...current].slice(0, 60);
        });
      });

      source.addEventListener('heartbeat', () => {
        if (disposed) return;
        setConnected(true);
        setLastHeartbeatAt(Date.now());
      });

      source.onerror = () => {
        if (disposed) return;
        setConnected(false);
        setError('SSE connection lost — retrying');
        source.close();
        const delay = Math.min(20_000, 2_000 * 2 ** Math.min(attempt, 3));
        retryRef.current = window.setTimeout(() => {
          if (!disposed) setAttempt((value) => value + 1);
        }, delay);
      };
    };

    connect();

    const watchdog = window.setInterval(() => {
      setLastHeartbeatAt((beat) => {
        if (beat && Date.now() - beat > 30_000) {
          setConnected(false);
          setAttempt((value) => value + 1);
        }
        return beat;
      });
    }, 15_000);

    return () => {
      disposed = true;
      sourceRef.current?.close();
      sourceRef.current = null;
      window.clearInterval(watchdog);
      if (retryRef.current) window.clearTimeout(retryRef.current);
    };
  }, [ready, user, attempt]);

  const value = React.useMemo<SSEContextValue>(
    () => ({ events, connected, lastHeartbeatAt, error, reconnect }),
    [events, connected, lastHeartbeatAt, error, reconnect]
  );

  return <SSEContext.Provider value={value}>{children}</SSEContext.Provider>;
};

export const useSSE = (): SSEContextValue => React.useContext(SSEContext);
