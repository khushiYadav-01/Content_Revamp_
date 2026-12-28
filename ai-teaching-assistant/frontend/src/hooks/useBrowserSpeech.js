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

export function useBrowserSpeech({ sendControl, language = "hi-IN" } = {}) {
  const [isRecording, setIsRecording] = useState(false);
  const [error,       setError]       = useState(null);
  const [caption,     setCaption]     = useState(null);   // {text, final}

  const recRef     = useRef(null);
  const wantedRef  = useRef(false);     // the teacher has the mic on (the browser may stop by itself)

  const startRecording = useCallback(() => {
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
        setError(`Speech recognition: ${event.error}`);
      }
    };
    // The browser ends recognition after a pause or about a minute; carry on while the mic is on.
    rec.onend = () => {
      if (!wantedRef.current) { setIsRecording(false); return; }
      try { rec.start(); } catch { setIsRecording(false); }
    };

    recRef.current = rec;
    wantedRef.current = true;
    try {
      rec.start();
      setIsRecording(true);
    } catch (err) {
      wantedRef.current = false;
      setError(err.message || "Could not start speech recognition");
    }
  }, [language, sendControl]);

  const stopRecording = useCallback(() => {
    wantedRef.current = false;
    recRef.current?.stop();
    recRef.current = null;
    setIsRecording(false);
    setCaption(null);
  }, []);

  // Release the mic if the page goes away mid-class.
  useEffect(() => () => { wantedRef.current = false; recRef.current?.abort(); }, []);

  return { isRecording, startRecording, stopRecording, error, caption, supported: !!Recognition };
}
