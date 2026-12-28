/**
 * src/hooks/useBrowserSpeech.js
 * ──────────────────────────────
 * Hears the teacher with the browser's own speech recognition (Chrome, Edge)
 * and sends what it hears — interim results included — over the class
 * WebSocket as {action: "speech", text, final}.
 *
 * Used when the server has no speech-to-text of its own ("ready" says
 * asr = "browser"). Needs no keys and no setup; the browser sends the audio to
 * its vendor's speech service.
 *
 * Usage:
 *   const { isRecording, startRecording, stopRecording, error, caption } =
 *     useBrowserSpeech({ sendControl, language: "hi-IN" });
 */

import { useState, useRef, useCallback, useEffect } from "react";

const Recognition = typeof window !== "undefined"
  ? window.SpeechRecognition || window.webkitSpeechRecognition
  : null;

const MESSAGES = {
  "network":                "Speech recognition needs the internet, and it is not reachable.",
  "audio-capture":          "No microphone was found.",
  "language-not-supported": "This browser cannot recognise Hindi speech.",
};

export function useBrowserSpeech({ sendControl, language = "hi-IN" } = {}) {
  const [isRecording, setIsRecording] = useState(false);
  const [error,       setError]       = useState(null);
  const [caption,     setCaption]     = useState(null);   // {text, final}

  const recRef     = useRef(null);
  const wantedRef  = useRef(false);     // the teacher has the mic on (the browser may stop by itself)

  const startRecording = useCallback(() => {
    if (wantedRef.current) return;          // already on
    setError(null);
    if (!Recognition) {
      setError("This browser has no speech recognition. Open the board in Chrome or Edge.");
      return;
    }
    const rec = new Recognition();
    rec.lang = language;
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;

    rec.onresult = (event) => {
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const text = event.results[i][0].transcript.trim();
        if (!text) continue;
        const final = event.results[i].isFinal;
        sendControl?.({ action: "speech", text, final });
        setCaption({ text, final });
      }
    };
    rec.onerror = (event) => {
      if (event.error === "no-speech" || event.error === "aborted") return;   // silence is not an error
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        wantedRef.current = false;
        setError("Microphone permission was denied.");
      } else {
        // network, audio-capture, language-not-supported…: restarting would only fail again
        wantedRef.current = false;
        setError(MESSAGES[event.error] || `Speech recognition stopped (${event.error}).`);
      }
    };
    // The browser ends recognition after a pause or about a minute; carry on while the mic is on.
    rec.onend = () => {
      if (!wantedRef.current || recRef.current !== rec) {
        if (recRef.current === rec) { recRef.current = null; setIsRecording(false); setCaption(null); }
        return;
      }
      // A recognizer that keeps ending at once is broken, not pausing: do not spin.
      const now = Date.now();
      quickEnds = now - startedAt < 1000 ? quickEnds + 1 : 0;
      if (quickEnds >= 3) {
        wantedRef.current = false; recRef.current = null;
        setIsRecording(false); setCaption(null);
        setError("Speech recognition keeps stopping. Check the mic and the internet connection.");
        return;
      }
      startedAt = now;
      try { rec.start(); } catch { wantedRef.current = false; recRef.current = null; setIsRecording(false); }
    };

    let startedAt = Date.now();
    let quickEnds = 0;

    recRef.current = rec;
    wantedRef.current = true;
    try {
      rec.start();
      setIsRecording(true);
    } catch (err) {
      wantedRef.current = false;
      recRef.current = null;
      setError(err.message || "Could not start speech recognition");
    }
  }, [language, sendControl]);

  const stopRecording = useCallback(() => {
    wantedRef.current = false;
    const rec = recRef.current;
    recRef.current = null;
    try { rec?.stop(); } catch { /* already stopped */ }
    setIsRecording(false);
    setCaption(null);
  }, []);

  // Release the mic if the page goes away mid-class.
  useEffect(() => () => { wantedRef.current = false; recRef.current?.abort(); }, []);

  return { isRecording, startRecording, stopRecording, error, caption, supported: !!Recognition };
}
