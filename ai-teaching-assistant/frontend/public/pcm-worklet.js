/**
 * public/pcm-worklet.js
 * ──────────────────────
 * Audio worklet for streaming ASR. Runs on the audio thread: collects mic
 * samples into ~100 ms frames, converts them to 16-bit PCM and posts each
 * frame to the page, which sends it over the class WebSocket.
 */

class PcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size   = Math.round(sampleRate / 10);                   // samples in 100 ms
    this.frame  = new Int16Array(this.size);
    this.filled = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;

    for (let i = 0; i < channel.length; i++) {
      const s = Math.max(-1, Math.min(1, channel[i]));
      this.frame[this.filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;

      if (this.filled === this.size) {
        const out = this.frame.buffer;
        this.port.postMessage(out, [out]);                        // transfer, no copy
        this.frame  = new Int16Array(this.size);                  // (the transferred one is now empty)
        this.filled = 0;
      }
    }
    return true;
  }
}

registerProcessor("pcm-processor", PcmProcessor);
