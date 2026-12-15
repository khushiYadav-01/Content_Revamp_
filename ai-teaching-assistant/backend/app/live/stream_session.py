"""
app/live/stream_session.py
───────────────────────────
Matching on streaming transcripts.

With streaming ASR the same sentence arrives many times while it is being
spoken: "ab hum", "ab hum mesolithic", "ab hum mesolithic padhenge", and then
once more as the final version. Matching runs on every one of them, so the
board reacts mid-sentence — and this module makes sure one spoken sentence
moves the board only once.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.live import matcher_v2
from app.live.matcher_v2 import (
    ChapterState, MatchResult,
    add_transcript_chunk, advance_beat, match_window, switch_topic_by_keyword,
)


@dataclass
class Utterance:
    """What has already been acted on in the sentence being spoken."""
    topic_done: bool = False   # a topic was announced in this sentence
    consumed:   int  = 0       # characters up to (and including) that announcement

    def reset(self) -> None:
        self.topic_done = False
        self.consumed   = 0


@dataclass
class StreamEvent:
    kind:   str                       # "show" | "beat"
    result: MatchResult | None = None
    beat_id: str | None = None


def on_transcript(state: ChapterState, utt: Utterance, text: str, final: bool) -> list[StreamEvent]:
    """
    Apply one interim or final transcript to the class state.
    Returns the board changes it caused, in order.
    """
    events: list[StreamEvent] = []
    text = text.strip()

    if text and not utt.topic_done:
        before_topic, before_beat = state.current_topic_id, state.current_beat_id
        result = switch_topic_by_keyword(state, text)
        if result:
            utt.topic_done = True
            utt.consumed   = len(text)
            if result.topic_id == before_topic:
                # Naming the topic already on screen is not a change: stay on its current beat.
                state.current_beat_id = before_beat
            else:
                events.append(StreamEvent("show", result=result))

    if final and text and not utt.topic_done and matcher_v2.EMBEDDING_FALLBACK_ENABLED:
        # Optional semantic fallback, on finished sentences only (it runs the embedding model).
        result = match_window(state, add_transcript_chunk(state, text))
        if result.action == "show":
            utt.topic_done = True
            utt.consumed   = len(text)
            events.append(StreamEvent("show", result=result))

    # Beat triggers count only for what was said after a topic announcement,
    # so the words that named the topic can't also pick a beat.
    if state.current_topic_id:
        beat_id = advance_beat(state, text[utt.consumed:])
        if beat_id:
            events.append(StreamEvent("beat", beat_id=beat_id))

    if final:
        utt.reset()
    return events
