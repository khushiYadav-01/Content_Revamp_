"""
app/live/asr_streaming.py
──────────────────────────
Streaming speech-to-text for the live class.

The browser sends raw 16-bit PCM over the class WebSocket in ~100 ms frames.
A transcriber turns that into a stream of transcripts — interim ones while the
teacher is still mid-sentence, then a final one at each pause — so a topic can
be matched a few hundred milliseconds after it is spoken instead of waiting
for a 7-second chunk to be uploaded and transcribed.

Provider: Google Cloud Speech-to-Text v2 (same service account as Vertex AI).
Configure in .env:

    ASR_PROVIDER=google            # "chunk" = old 7-second upload path
    ASR_STREAM_LOCATION=global     # "us" / "eu" for chirp_3
    ASR_STREAM_MODEL=long          # or chirp_3
    ASR_STREAM_LANGUAGES=hi-IN     # comma-separated; several only on global/us/eu

If the provider cannot start or fails mid-class, the server tells the board to
fall back to the chunk path, so a class is never left without a mic.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import AsyncIterator, Optional

# Google closes a stream after 5 minutes; start a fresh one well before that.
STREAM_MAX_SECONDS = 240
# Hard limit on audio per streaming request.
MAX_AUDIO_BYTES = 25_600
# Models that accept phrase hints (the `long` model does not, for Hindi).
_HINT_MODELS = {"short", "chirp_2", "chirp_3"}


@dataclass(frozen=True)
class Transcript:
    text:  str
    final: bool


def asr_provider() -> str:
    return os.getenv("ASR_PROVIDER", "google").strip().lower()


def split_audio(chunk: bytes, limit: int = MAX_AUDIO_BYTES) -> list[bytes]:
    """Split a frame that is over the per-request limit (on an even byte, i.e. whole samples)."""
    limit -= limit % 2
    return [chunk[i:i + limit] for i in range(0, len(chunk), limit)]


def read_response(results) -> list[Transcript]:
    """
    Turn one StreamingRecognizeResponse into transcripts.

    A response holds zero or more finished results followed by the still-changing
    part of the sentence (itself possibly split into a stable and an unstable
    piece). Finished results come out one by one; the rest is joined into a
    single interim transcript.
    """
    out: list[Transcript] = []
    interim: list[str] = []
    for result in results:
        if not result.alternatives:
            continue
        text = result.alternatives[0].transcript
        if result.is_final:
            if text.strip():
                out.append(Transcript(text.strip(), True))
        else:
            interim.append(text)
    joined = " ".join("".join(interim).split())
    if joined:
        out.append(Transcript(joined, False))
    return out


class GoogleStreamingTranscriber:
    """Speech-to-Text v2 StreamingRecognize, restarted transparently before the 5-minute limit."""

    def __init__(self) -> None:
        from google.api_core.client_options import ClientOptions
        from google.cloud.speech_v2 import SpeechAsyncClient
        from app.llm_client import VERTEX_PROJECT   # also resolves GOOGLE_APPLICATION_CREDENTIALS

        self.location  = os.getenv("ASR_STREAM_LOCATION", "global").strip()
        self.model     = os.getenv("ASR_STREAM_MODEL", "long").strip()
        self.languages = [c.strip() for c in os.getenv("ASR_STREAM_LANGUAGES", "hi-IN").split(",") if c.strip()]
        self.recognizer = f"projects/{VERTEX_PROJECT}/locations/{self.location}/recognizers/_"

        endpoint = "speech.googleapis.com" if self.location == "global" \
            else f"{self.location}-speech.googleapis.com"
        self._client = SpeechAsyncClient(client_options=ClientOptions(api_endpoint=endpoint))

    def _streaming_config(self, sample_rate: int, hints: list[str]):
        from google.cloud.speech_v2.types import cloud_speech as cs

        config = cs.RecognitionConfig(
            explicit_decoding_config=cs.ExplicitDecodingConfig(
                encoding=cs.ExplicitDecodingConfig.AudioEncoding.LINEAR16,
                sample_rate_hertz=sample_rate,
                audio_channel_count=1,
            ),
            model=self.model,
            language_codes=self.languages,
        )
        if hints and self.model in _HINT_MODELS:
            # Bias recognition towards this chapter's names and terms.
            config.adaptation = cs.SpeechAdaptation(phrase_sets=[
                cs.SpeechAdaptation.AdaptationPhraseSet(inline_phrase_set=cs.PhraseSet(
                    phrases=[cs.PhraseSet.Phrase(value=h, boost=10) for h in hints],
                )),
            ])
        return cs.StreamingRecognitionConfig(
            config=config,
            streaming_features=cs.StreamingRecognitionFeatures(interim_results=True),
        )

    async def stream(
        self,
        audio: "asyncio.Queue[Optional[bytes]]",
        sample_rate: int,
        hints: list[str],
    ) -> AsyncIterator[Transcript]:
        """Yield transcripts for audio taken from the queue until a None arrives."""
        from google.cloud.speech_v2.types import cloud_speech as cs

        streaming_config = self._streaming_config(sample_rate, hints)
        finished = False

        while not finished:
            started = time.monotonic()

            async def requests():
                nonlocal finished
                yield cs.StreamingRecognizeRequest(recognizer=self.recognizer, streaming_config=streaming_config)
                while time.monotonic() - started < STREAM_MAX_SECONDS:
                    try:
                        chunk = await asyncio.wait_for(audio.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue
                    if chunk is None:
                        finished = True
                        return
                    for part in split_audio(chunk):
                        yield cs.StreamingRecognizeRequest(audio=part)
                # Time limit reached: end this stream. Audio keeps queueing and
                # the next stream picks it up, so nothing the teacher says is lost.

            responses = await self._client.streaming_recognize(requests=requests())
            async for response in responses:
                for transcript in read_response(response.results):
                    yield transcript


def create_transcriber():
    """
    The configured streaming transcriber, or None to use the 7-second chunk path
    (ASR_PROVIDER=chunk, or the provider's library / credentials are missing).
    """
    if asr_provider() != "google":
        return None
    try:
        return GoogleStreamingTranscriber()
    except Exception as exc:
        print(f"[asr] streaming unavailable, using chunk mode: {exc}")
        return None


def collect_hints(metadata: list[dict], aliases: dict[str, list[str]], content: dict[str, dict]) -> list[str]:
    """Topic names, aliases and storyboard trigger words of a chapter, as phrase hints."""
    seen: set[str] = set()
    hints: list[str] = []

    def add(phrase: str) -> None:
        phrase = " ".join(str(phrase).split())
        key = phrase.lower()
        if 3 <= len(phrase) <= 100 and key not in seen:
            seen.add(key)
            hints.append(phrase)

    for topic in metadata:
        add(topic["topic_text"])
        for alias in aliases.get(topic["topic_id"], []):
            add(alias)
        for beat in (content.get(topic["topic_id"], {}).get("storyboard") or {}).get("beats", []):
            for trigger in beat.get("triggers", []):
                add(trigger)
    return hints[:500]
