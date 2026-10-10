/**
 * src/hooks/useWebSocket.js
 * ──────────────────────────
 * WebSocket hook for v2 backend (/ws/live/{session_id}?subject=...&chapter_name=...).
 *
 * Protocol changes from v1:
 *  - WS sends: plain text (transcript chunks) | JSON {action: reset/force_topic/end_session}
 *  - WS receives: {action: ready/show/keep/blank/pong/error}
 *  - "show" now includes topic_id + topic_text + assets[] directly (no second fetch needed)
 *  - "blank" clears the display
 *  - "ready" delivers the full topic list for the topic panel
 */

import { useEffect, useState, useRef, useCallback } from "react";

const WS_BASE = import.meta.env.VITE_WS_BASE_URL || "";

export function useLiveClassSocket(sessionId, subject, chapterName) {
  const [currentTopic,    setCurrentTopic]    = useState(null);   // {topic_id, topic_text, assets, score}
  const [topicList,       setTopicList]       = useState([]);     // full chapter topic list for panel
  const [isConnected,     setIsConnected]     = useState(false);
  const [isReady,         setIsReady]         = useState(false);  // chapter loaded on server
  const [connectionError, setConnectionError] = useState(null);
  const wsRef        = useRef(null);
  const heartbeatRef = useRef(null);
  const topicListRef = useRef([]);  // mirror of topicList accessible in callbacks

  useEffect(() => {
    if (!sessionId || !subject || !chapterName) return;

    const params = new URLSearchParams({
      subject,
      chapter_name: chapterName,
    });
    const wsUrl = `${WS_BASE}/ws/live/${encodeURIComponent(sessionId)}?${params}`;
    const ws    = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setIsConnected(true);
      setConnectionError(null);
      // Heartbeat every 20s
      heartbeatRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send("ping");
      }, 20_000);
    };

    ws.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }

      switch (msg.action) {
        case "ready":
          setIsReady(true);
          setTopicList(msg.topics || []);
          topicListRef.current = msg.topics || [];
          break;

        case "show":
          setCurrentTopic({
            topic_id:   msg.topic_id,
            topic_text: msg.topic_text,
            assets:     msg.assets || [],
            score:      msg.score,
            summary:    msg.summary || {},
          });
          break;

        case "blank":
          // In keyword-only mode: blank means "no keyword fired this chunk"
          // Do NOT clear currentTopic — keep showing last matched topic
          // until teacher announces the next one.
          break;

        case "keep":
        case "pong":
        case "state_reset":
        case "session_ended":
          break;

        case "error":
          setConnectionError(msg.message || "Server error");
          break;

        default:
          break;
      }
    };

    ws.onerror = () => {
      setConnectionError("WebSocket error — check if backend is running");
      setIsConnected(false);
    };

    ws.onclose = () => {
      setIsConnected(false);
      setIsReady(false);
      clearInterval(heartbeatRef.current);
    };

    return () => {
      clearInterval(heartbeatRef.current);
      ws.close();
    };
  }, [sessionId, subject, chapterName]);

  const sendTranscript = useCallback((text) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(text);
    }
  }, []);

  const resetSession = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "reset" }));
    }
    setCurrentTopic(null);   // clear display immediately
  }, []);

  const forceTopicById = useCallback((topicId) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      // Optimistic update: immediately show topic title + empty assets
      // so the UI switches topic_id instantly (no waiting for DB round-trip)
      const topicMeta = topicListRef.current.find(t => t.topic_id === topicId);
      if (topicMeta) {
        setCurrentTopic({
          topic_id:   topicId,
          topic_text: topicMeta.topic_text,
          assets:     [],       // will be filled when server responds
          score:      1.0,
        });
      }
      wsRef.current.send(JSON.stringify({ action: "force_topic", topic_id: topicId }));
    }
  }, []);

  const endSession = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "end_session" }));
    }
    setCurrentTopic(null);
    setIsReady(false);
  }, []);

  return {
    currentTopic,
    topicList,
    isConnected,
    isReady,
    connectionError,
    sendTranscript,
    resetSession,
    forceTopicById,
    endSession,
  };
}
