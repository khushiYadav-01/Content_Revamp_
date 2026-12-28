/**
 * src/hooks/useAudioRecorder.js
 * ────────────────────────────────
 * Custom React hook that:
 *   1. Captures microphone audio via the browser MediaRecorder API
 *   2. Sends 7-second audio blobs to POST /api/audio/transcribe (Whisper)
 *   3. Forwards the returned transcript text over the WebSocket connection
 *      so the live matching pipeline can process it
 *
 * Usage:
 *   const { isRecording, startRecording, stopRecording, error } =
 *     useAudioRecorder({ sendTranscript, language: "hi" });
 */

import { useState, useRef, useCallback, useEffect } from "react";

const API_BASE      = import.meta.env.VITE_API_BASE_URL || "";
const CHUNK_MS      = 7000;   // send an audio chunk every 7 seconds
const MIME_PRIORITY = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4",
  "audio/ogg;codecs=opus",
];

function getSupportedMimeType() {
  return MIME_PRIORITY.find((t) => MediaRecorder.isTypeSupported(t)) || "";
}

export function useAudioRecorder({ sendTranscript, language = "hi" } = {}) {
  const [isRecording, setIsRecording] = useState(false);
  const [error,       setError]       = useState(null);

  const mediaRecorderRef = useRef(null);
  const streamRef        = useRef(null);
  const intervalRef      = useRef(null);
  const runRef           = useRef(0);      // changes on every start and stop: a slow start can tell it was cancelled
  const busyRef          = useRef(false);  // starting or recording

  // ── Transcribe a blob via the backend Whisper endpoint ───────────────────
  const transcribeBlob = useCallback(async (blob) => {
    if (!blob || blob.size === 0) return;
    try {
      const form = new FormData();
      form.append("file",     blob, `chunk.${blob.type.includes("mp4") ? "mp4" : "webm"}`);
      form.append("language", language);

      const res  = await fetch(`${API_BASE}/api/audio/transcribe`, {
        method: "POST",
        body:   form,
      });
      if (!res.ok) return;

      const data = await res.json();
      if (data.transcript?.trim()) {
        sendTranscript?.(data.transcript.trim());
      }
    } catch (err) {
      console.warn("[useAudioRecorder] transcribe error:", err);
    }
  }, [language, sendTranscript]);

  // ── Start recording ───────────────────────────────────────────────────────
  const startRecording = useCallback(async () => {
    if (busyRef.current) return;            // a second click while the first is still starting
    busyRef.current = true;
    const run = ++runRef.current;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      // Stopped (or the class ended) while the permission prompt was open: let the mic go.
      if (run !== runRef.current) { stream.getTracks().forEach((t) => t.stop()); return; }
      streamRef.current = stream;

      const mimeType = getSupportedMimeType();
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      mediaRecorderRef.current = recorder;

      const chunks = [];

      recorder.ondataavailable = (e) => {
        if (e.data?.size > 0) chunks.push(e.data);
      };

      // Every CHUNK_MS: stop current, flush, start new recorder
      intervalRef.current = setInterval(() => {
        if (recorder.state === "recording") {
          recorder.stop();
          recorder.onstop = () => {
            const blob = new Blob(chunks.splice(0), { type: mimeType || "audio/webm" });
            transcribeBlob(blob);
            // Restart recording for the next chunk
            if (streamRef.current?.active) {
              recorder.start();
            }
          };
        }
      }, CHUNK_MS);

      recorder.start();
      setIsRecording(true);
    } catch (err) {
      if (run !== runRef.current) return;
      busyRef.current = false;
      clearInterval(intervalRef.current);
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      setError(err.message || "Microphone access denied");
      console.error("[useAudioRecorder] start error:", err);
    }
  }, [transcribeBlob]);

  // ── Stop recording ────────────────────────────────────────────────────────
  const stopRecording = useCallback(() => {
    runRef.current += 1;
    busyRef.current = false;
    clearInterval(intervalRef.current);
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    mediaRecorderRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setIsRecording(false);
  }, []);

  // Release the mic if the page goes away mid-class.
  useEffect(() => () => {
    runRef.current += 1;
    clearInterval(intervalRef.current);
    streamRef.current?.getTracks().forEach((t) => t.stop());
  }, []);

  return { isRecording, startRecording, stopRecording, error };
}
