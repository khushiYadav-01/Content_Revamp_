/**
 * src/hooks/useAudioStreamer.js
 * ──────────────────────────────
 * Streams the microphone to the server for streaming ASR.
 *
 * Instead of recording 7-second blobs (useAudioRecorder), the mic is read as
 * raw PCM and sent over the class WebSocket in ~100 ms frames, so the server
 * can transcribe — and match — while the teacher is still mid-sentence.
 *
 * Usage:
 *   const { isRecording, startRecording, stopRecording, error } =
 *     useAudioStreamer({ sendAudio, sendControl });
 */

import { useState, useRef, useCallback, useEffect } from "react";

export function useAudioStreamer({ sendAudio, sendControl } = {}) {
  const [isRecording, setIsRecording] = useState(false);
  const [error,       setError]       = useState(null);

  const streamRef  = useRef(null);
  const contextRef = useRef(null);
  const runRef     = useRef(0);      // changes on every start and stop: a slow start can tell it was cancelled
  const busyRef    = useRef(false);  // starting or recording

  const teardown = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    contextRef.current?.close().catch(() => {});
    streamRef.current  = null;
    contextRef.current = null;
  }, []);

  const startRecording = useCallback(async () => {
    if (busyRef.current) return;            // a second click while the first is still starting
    busyRef.current = true;
    const run = ++runRef.current;
    const cancelled = () => run !== runRef.current;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      // Stopped (or the class ended) while the permission prompt was open: let the mic go.
      if (cancelled()) { stream.getTracks().forEach((t) => t.stop()); return; }
      streamRef.current = stream;

      // 16 kHz is all speech recognition needs. A browser that can't resample the
      // mic to it gives its own rate instead, and the server is told which.
      let context;
      try {
        context = new AudioContext({ sampleRate: 16000 });
      } catch {
        context = new AudioContext();
      }
      contextRef.current = context;

      await context.audioWorklet.addModule("/pcm-worklet.js");
      if (cancelled()) { context.close().catch(() => {}); return; }
      const source = context.createMediaStreamSource(stream);
      const worklet = new AudioWorkletNode(context, "pcm-processor");
      worklet.port.onmessage = (e) => sendAudio?.(e.data);
      source.connect(worklet);            // not connected to the speakers: nothing is played back

      sendControl?.({ action: "audio_start", sample_rate: context.sampleRate });
      setIsRecording(true);
    } catch (err) {
      if (cancelled()) return;
      busyRef.current = false;
      teardown();
      setError(err.message || "Microphone access denied");
      console.error("[useAudioStreamer] start error:", err);
    }
  }, [sendAudio, sendControl, teardown]);

  const stopRecording = useCallback(() => {
    runRef.current += 1;
    busyRef.current = false;
    teardown();
    sendControl?.({ action: "audio_stop" });
    setIsRecording(false);
  }, [sendControl, teardown]);

  // Release the mic if the page goes away mid-class.
  useEffect(() => () => { runRef.current += 1; teardown(); }, [teardown]);

  return { isRecording, startRecording, stopRecording, error };
}
