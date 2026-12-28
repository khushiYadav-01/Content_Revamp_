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
 *  - "ready" delivers the full topic list for the topic panel, and with it every
 *    topic's assets, summary and storyboard — kept locally and its images
 *    preloaded, so switching topic or beat in class needs no network at all
 *  - "beat" moves the current topic's storyboard to another beat
 *  - "reveal" makes one more element of a beat visible (a map pin, a timeline
 *    event, a table row…) — the board builds up as the teacher talks
 *  - streaming ASR: the mic's PCM frames go up as binary messages; "transcript"
 *    brings back what was heard (live caption); "asr_fallback" means streaming
 *    is unavailable and the board must use 7-second chunk uploads instead
 */

import { useEffect, useState, useRef, useCallback } from "react";

const WS_BASE = import.meta.env.VITE_WS_BASE_URL || "";

/** Warm the browser cache so a visual appears the moment it is asked for. */
const preloaded = new Set();
function preloadImages(topics) {
  for (const t of topics) {
    const urls = [
      ...(t.storyboard?.beats || []).map((b) => b.data?.url),
      ...(t.assets || []).slice(0, 4).map((a) => a.cdn_url || a.source_url),
    ];
    for (const url of urls) {
      if (!url || preloaded.has(url)) continue;
      preloaded.add(url);
      const img = new Image();
      img.decoding = "async";
      img.src = url;
    }
  }
}

/** Before the server says otherwise: only elements that have no reveal words are visible. */
function initialRevealed(storyboard) {
  const out = {};
  for (const beat of storyboard?.beats || []) {
    if (!beat.parts) continue;                       // no parts → the stage shows everything
    out[beat.id] = beat.parts.flatMap((keys, i) => (keys.length ? [] : [i]));
  }
  return out;
}

function allParts(storyboard, beatId) {
  const beat = (storyboard?.beats || []).find((b) => b.id === beatId);
  return beat?.parts ? beat.parts.map((_, i) => i) : null;
}

export function useLiveClassSocket(sessionId, subject, chapterName) {
  const [currentTopic,    setCurrentTopic]    = useState(null);   // {topic_id, topic_text, assets, score, storyboard}
  const [currentBeatId,   setCurrentBeatId]   = useState(null);   // beat of currentTopic.storyboard on screen
  const [revealed,        setRevealed]        = useState({});     // {beatId: [visible element indexes]}
  const [latestPart,      setLatestPart]      = useState({});     // {beatId: element just spoken about}
  const [topicList,       setTopicList]       = useState([]);     // full chapter topic list for panel
  const [isConnected,     setIsConnected]     = useState(false);
  const [isReady,         setIsReady]         = useState(false);  // chapter loaded on server
  const [connectionError, setConnectionError] = useState(null);
  const [asrMode,         setAsrMode]         = useState("chunk"); // "stream" | "browser" | "chunk"
  const [liveCaption,     setLiveCaption]     = useState(null);    // {text, final}
  const wsRef        = useRef(null);
  const heartbeatRef = useRef(null);
  const topicListRef = useRef([]);  // mirror of topicList accessible in callbacks
  const topicIdRef   = useRef(null); // topic on screen, for callbacks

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
          setAsrMode(["stream", "browser"].includes(msg.asr) ? msg.asr : "chunk");
          setTopicList(msg.topics || []);
          topicListRef.current = msg.topics || [];
          preloadImages(msg.topics || []);
          break;

        case "show": {
          const local = topicListRef.current.find(t => t.topic_id === msg.topic_id) || {};
          setCurrentTopic({
            topic_id:   msg.topic_id,
            topic_text: msg.topic_text,
            assets:     msg.assets || local.assets || [],
            score:      msg.score,
            summary:    msg.summary || local.summary || {},
            storyboard: local.storyboard || null,
          });
          setCurrentBeatId(msg.beat_id || local.storyboard?.beats?.[0]?.id || null);
          setRevealed(msg.revealed || initialRevealed(local.storyboard));
          setLatestPart({});
          topicIdRef.current = msg.topic_id;
          break;
        }

        case "beat":
          setCurrentBeatId(msg.beat_id);
          break;

        case "reveal":
          if (msg.topic_id !== topicIdRef.current) break;
          setRevealed((prev) => ({ ...prev, [msg.beat_id]: msg.parts || [] }));
          if (msg.latest != null) setLatestPart((prev) => ({ ...prev, [msg.beat_id]: msg.latest }));
          break;

        case "transcript":
          setLiveCaption({ text: msg.text, final: !!msg.final });
          break;

        case "asr_fallback":
          console.warn("[ws] streaming ASR unavailable, using chunk uploads:", msg.message);
          setAsrMode("chunk");
          setLiveCaption(null);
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

  /** One PCM frame from the mic (ArrayBuffer) → server, for streaming ASR. */
  const sendAudio = useCallback((buffer) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(buffer);
    }
  }, []);

  const sendControl = useCallback((message) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message));
    }
  }, []);

  const resetSession = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "reset" }));
    }
    setCurrentTopic(null);   // clear display immediately
    setCurrentBeatId(null);
    setRevealed({});
    setLatestPart({});
    topicIdRef.current = null;
  }, []);

  const forceTopicById = useCallback((topicId) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      // Everything for the topic is already here (sent with "ready"), so the
      // board switches at once; the server is told so its state stays in step.
      const topicMeta = topicListRef.current.find(t => t.topic_id === topicId);
      if (topicMeta) {
        setCurrentTopic({
          topic_id:   topicId,
          topic_text: topicMeta.topic_text,
          assets:     topicMeta.assets || [],
          score:      1.0,
          summary:    topicMeta.summary || {},
          storyboard: topicMeta.storyboard || null,
        });
        setCurrentBeatId(topicMeta.storyboard?.beats?.[0]?.id || null);
        // the server's "show" follows with what was already revealed in this class
        setRevealed(initialRevealed(topicMeta.storyboard));
        setLatestPart({});
        topicIdRef.current = topicId;
      }
      wsRef.current.send(JSON.stringify({ action: "force_topic", topic_id: topicId }));
    }
  }, []);

  /** Teacher tapped a beat (or used the clicker): go there and show all of it. */
  const selectBeat = useCallback((beatId) => {
    setCurrentBeatId(beatId);
    const topic = topicListRef.current.find((t) => t.topic_id === topicIdRef.current);
    const all = allParts(topic?.storyboard, beatId);
    if (all) setRevealed((prev) => ({ ...prev, [beatId]: all }));
    setLatestPart((prev) => ({ ...prev, [beatId]: null }));
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "force_beat", beat_id: beatId }));
    }
  }, []);

  const endSession = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "end_session" }));
    }
    setCurrentTopic(null);
    setCurrentBeatId(null);
    setIsReady(false);
  }, []);

  return {
    currentTopic,
    currentBeatId,
    revealed,
    latestPart,
    selectBeat,
    topicList,
    isConnected,
    isReady,
    connectionError,
    asrMode,
    liveCaption,
    sendAudio,
    sendControl,
    sendTranscript,
    resetSession,
    forceTopicById,
    endSession,
  };
}
