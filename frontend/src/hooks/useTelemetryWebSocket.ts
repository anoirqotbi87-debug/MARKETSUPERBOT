import { useEffect, useRef, useCallback } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { getApiAccessToken } from '@/services/api';

const WS_URL = `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws/telemetry`;

export function useTelemetryWebSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<number | null>(null);
  const reconnectAttempts = useRef(0);
  const maxReconnectAttempts = 10;

  const setWsConnected = useTelemetryStore((s) => s.setWsConnected);
  const setWsConnecting = useTelemetryStore((s) => s.setWsConnecting);
  const setWsError = useTelemetryStore((s) => s.setWsError);
  const handleMessage = useTelemetryStore((s) => s.handleMessage);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    const token = getApiAccessToken();
    if (!token) {
      setWsError('API access token is required');
      return;
    }

    setWsConnecting(true);
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      ws.send(JSON.stringify({ type: 'auth', token }));
      reconnectAttempts.current = 0;
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        handleMessage(msg);
        setWsConnected(true);
      } catch (e) {
        console.error('Failed to parse WS message:', e);
      }
    };

    ws.onclose = (event) => {
      setWsConnected(false);
      if (event.code === 1008) {
        sessionStorage.removeItem('apiAccessToken');
        setWsError('API access token rejected');
        return;
      }
      if (reconnectAttempts.current < maxReconnectAttempts) {
        const delay = Math.min(1000 * 2 ** reconnectAttempts.current, 30000);
        reconnectTimeoutRef.current = window.setTimeout(() => {
          reconnectAttempts.current++;
          connect();
        }, delay);
      } else {
        setWsError('Max reconnection attempts reached');
      }
    };

    ws.onerror = () => {
      setWsError('WebSocket connection error');
    };
  }, [setWsConnected, setWsConnecting, setWsError, handleMessage]);

  const disconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setWsConnected(false);
  }, [setWsConnected]);

  useEffect(() => {
    connect();
    return () => disconnect();
  }, [connect, disconnect]);

  return { connect, disconnect };
}