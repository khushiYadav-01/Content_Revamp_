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

  const teardown = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    contextRef.current?.close().catch(() => {});
    streamRef.current  = null;
    contextRef.current = null;
  }, []);

  const startRecording = useCallback(async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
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
      const source = context.createMediaStreamSource(stream);
      const worklet = new AudioWorkletNode(context, "pcm-processor");
      worklet.port.onmessage = (e) => sendAudio?.(e.data);
      source.connect(worklet);            // not connected to the speakers: nothing is played back

      sendControl?.({ action: "audio_start", sample_rate: context.sampleRate });
      setIsRecording(true);
    } catch (err) {
      teardown();
      setError(err.message || "Microphone access denied");
      console.error("[useAudioStreamer] start error:", err);
    }
  }, [sendAudio, sendControl, teardown]);

  const stopRecording = useCallback(() => {
    teardown();
    sendControl?.({ action: "audio_stop" });
    setIsRecording(false);
  }, [sendControl, teardown]);

  // Release the mic if the page goes away mid-class.
  useEffect(() => teardown, [teardown]);

  return { isRecording, startRecording, stopRecording, error };
}
