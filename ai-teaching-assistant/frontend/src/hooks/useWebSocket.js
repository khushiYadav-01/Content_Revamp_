/**
 * src/hooks/useWebSocket.js
 * ──────────────────────────
 * Custom React hook that maintains the WebSocket connection to the backend
 * live classroom endpoint and exposes the current card to display.
 */

import { useEffect, useState, useRef, useCallback } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";
const WS_BASE  = import.meta.env.VITE_WS_BASE_URL  || "";

export function useLiveClassSocket(lectureId, subject) {
  const [currentCard,     setCurrentCard]     = useState(null);
  const [isConnected,     setIsConnected]     = useState(false);
  const [connectionError, setConnectionError] = useState(null);
  const wsRef             = useRef(null);
  const heartbeatRef      = useRef(null);

  // ── Fetch full concept details after a matched event ─────────────────────
  const fetchConceptDetails = useCallback(async (conceptId, metadata) => {
    try {
      const res  = await fetch(`${API_BASE}/api/concept/${conceptId}`);
      const data = await res.json();
      if (data.concept) {
        setCurrentCard({
          action:     "show",
          concept_id: conceptId,
          metadata:   data.concept,
          assets:     data.assets || [],
        });
      } else {
        setCurrentCard({ action: "show", concept_id: conceptId, metadata, assets: [] });
      }
    } catch {
      setCurrentCard({ action: "show", concept_id: conceptId, metadata, assets: [] });
    }
  }, []);

  // ── WebSocket setup ────────────────────────────────────────────────────────
  useEffect(() => {
    if (!lectureId || !subject) return;

    const wsUrl = `${WS_BASE}/ws/live-class/${lectureId}?subject=${encodeURIComponent(subject)}`;
    const ws    = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setIsConnected(true);
      setConnectionError(null);
      // Send heartbeat every 20s to keep the connection alive
      heartbeatRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send("ping");
      }, 20_000);
    };

    ws.onmessage = (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }

      if (data.action === "show") {
        // Pre-indexed concept matched — fetch full details
        fetchConceptDetails(data.concept_id, data.metadata);
      } else if (data.action === "show_fallback") {
        // Live fallback content (facts + images from APIs)
        setCurrentCard({ action: "show_fallback", ...data.data });
      }
      // Ignore: pong, state_reset, error
    };

    ws.onerror = () => {
      setConnectionError("WebSocket connection error — retrying...");
      setIsConnected(false);
    };

    ws.onclose = () => {
      setIsConnected(false);
      clearInterval(heartbeatRef.current);
    };

    return () => {
      clearInterval(heartbeatRef.current);
      ws.close();
    };
  }, [lectureId, subject, fetchConceptDetails]);

  // ── Expose a method to send transcript windows manually (for testing) ─────
  const sendTranscript = useCallback((text) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(text);
    }
  }, []);

  // ── Send a session reset ──────────────────────────────────────────────────
  const resetSession = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "reset" }));
    }
    setCurrentCard(null);
  }, []);

  return { currentCard, isConnected, connectionError, sendTranscript, resetSession };
}
