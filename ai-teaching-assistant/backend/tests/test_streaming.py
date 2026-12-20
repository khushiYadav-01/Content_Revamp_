"""Streaming ASR: matching on interim transcripts, and the audio WebSocket flow with a fake provider."""

from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.live.asr_streaming import MAX_AUDIO_BYTES, Transcript, collect_hints, read_response, split_audio
from app.live.beats import build_beat_index
from app.live.matcher_v2 import ChapterState, _TRIGGER_PATTERNS, build_topic_patterns, keyword_match
from app.live.follow import Follower

T1, T2 = "topic-meso", "topic-sites"

BOARD = {"version": 1, "beats": [
    {"id": "b1", "type": "key_facts", "title": "Basics", "caption": "", "triggers": ["middle stone age"],
     "data": {"points": ["a", "b"]}},
    {"id": "b2", "type": "map", "title": "Sites", "caption": "", "triggers": ["bagor", "बागोर"],
     "data": {"places": [{"name": "Bagor", "lat": 25.36, "lng": 74.37, "note": ""}]}},
]}


def make_state() -> ChapterState:
    return ChapterState(
        subject="History", chapter_name="Stone Age",
        matrix=np.zeros((2, 4), dtype=np.float32),
        metadata=[{"topic_id": T1, "topic_slug": "meso", "topic_text": "Mesolithic", "order_index": 0},
                  {"topic_id": T2, "topic_slug": "sites", "topic_text": "Major sites", "order_index": 1}],
        aliases={T1: ["madhya pashan kal", "मध्य पाषाण काल"], T2: []},
        content={T1: {"assets": [], "summary": {}, "storyboard": BOARD},
                 T2: {"assets": [], "summary": {}, "storyboard": None}},
        beat_index={T1: build_beat_index(BOARD), T2: []},
    )


# ── matching on partial transcripts ──────────────────────────────────────────

def feed(state, follower, *steps):
    """Feed (text, final) steps; return the flat list of (kind, topic_or_beat) — reveals left out."""
    seen = []
    for text, final in steps:
        for e in follower.on_transcript(text, final, 0.0):
            if e.kind != "reveal":
                seen.append((e.kind, e.result.topic_id if e.kind == "show" else e.beat_id))
    return seen


def test_topic_fires_mid_sentence_and_only_once():
    state = make_state(); utt = Follower(state)
    seen = feed(state, utt,
                ("ab", False),
                ("ab hum", False),
                ("ab hum mesolithic", False),             # announced here, before the sentence ends
                ("ab hum mesolithic padhenge", False),
                ("ab hum mesolithic padhenge dhyan se", True))
    assert seen == [("show", T1)]
    assert state.current_beat_id == "b1"


def test_beat_follows_within_the_same_and_later_sentences():
    state = make_state(); utt = Follower(state)
    seen = feed(state, utt,
                ("ab hum mesolithic padhenge", False),
                ("ab hum mesolithic padhenge rajasthan ke bagor mein", False),   # same sentence
                ("ab hum mesolithic padhenge rajasthan ke bagor mein", True),
                ("isko middle stone", False),
                ("isko middle stone age bhi kehte hain", True))
    assert seen == [("show", T1), ("beat", "b2"), ("beat", "b1")]


def test_renaming_the_topic_on_screen_does_not_reset_the_board():
    state = make_state(); utt = Follower(state)
    feed(state, utt, ("ab hum mesolithic padhenge", True), ("yahan बागोर है", True))
    assert state.current_beat_id == "b2"
    assert feed(state, utt, ("to mesolithic ke baare mein aur dekhte hain", True)) == []
    assert state.current_beat_id == "b2"


def test_devanagari_alias_and_switch_to_topic_without_storyboard():
    state = make_state(); utt = Follower(state)
    assert feed(state, utt, ("अब हम मध्य पाषाण काल पढ़ेंगे", True)) == [("show", T1)]   # "ab hum {kw}"
    assert feed(state, utt, ("our next topic is major sites", True)) == [("show", T2)]
    assert state.current_beat_id is None
    assert feed(state, utt, ("bagor bhi ek site hai", True)) == []       # T2 has no beats


def test_precompiled_patterns_agree_with_per_pattern_matching():
    import re
    state = make_state()
    patterns = build_topic_patterns(state.metadata, state.aliases)
    assert [tid for tid, _ in patterns] == [T1, T2]
    for text in ["let's discuss mesolithic now", "major sites ke baare mein", "aaj hum madhya pashan kal",
                 "mesolithic", "kuch bhi", "move on to major sites"]:
        legacy = None
        for topic in state.metadata:
            kws = [topic["topic_text"].lower()] + state.aliases[topic["topic_id"]]
            if any(re.search(p.replace("{kw}", re.escape(k)), text, re.I) for k in kws for p in _TRIGGER_PATTERNS):
                legacy = topic["topic_id"]
                break
        assert keyword_match(text, state) == legacy, text


# ── provider plumbing ────────────────────────────────────────────────────────

def _result(text, final):
    return SimpleNamespace(alternatives=[SimpleNamespace(transcript=text)], is_final=final)


def test_read_response_separates_final_and_interim():
    assert read_response([_result("ab hum", False), _result(" mesolithic", False)]) == \
        [Transcript("ab hum mesolithic", False)]
    assert read_response([_result(" pehla vakya ", True), _result("doosra", False)]) == \
        [Transcript("pehla vakya", True), Transcript("doosra", False)]
    assert read_response([SimpleNamespace(alternatives=[], is_final=False)]) == []


def test_split_audio_respects_request_limit():
    parts = split_audio(b"\x00" * (MAX_AUDIO_BYTES * 2 + 10))
    assert [len(p) for p in parts] == [MAX_AUDIO_BYTES, MAX_AUDIO_BYTES, 10]
    assert split_audio(b"ab") == [b"ab"]


def test_collect_hints_dedupes_names_aliases_and_triggers():
    state = make_state()
    hints = collect_hints(state.metadata, state.aliases, state.content)
    assert hints == ["Mesolithic", "madhya pashan kal", "मध्य पाषाण काल",
                     "middle stone age", "bagor", "बागोर", "Major sites"]


# ── WebSocket with a fake streaming provider ─────────────────────────────────

class FakeTranscriber:
    """Emits one scripted transcript per audio frame received."""
    def __init__(self, script, fail_after=None):
        self.script, self.fail_after, self.seen = list(script), fail_after, {}

    async def stream(self, audio, sample_rate, hints):
        self.seen = {"sample_rate": sample_rate, "hints": hints, "frames": 0}
        while True:
            chunk = await audio.get()
            if chunk is None:
                return
            self.seen["frames"] += 1
            if self.fail_after is not None and self.seen["frames"] > self.fail_after:
                raise RuntimeError("quota exceeded")
            if self.script:
                yield self.script.pop(0)


def connect(monkeypatch, transcriber):
    state = make_state()

    async def fake_load_chapter(subject, chapter_name):
        return state

    async def no_chapter(subject, chapter_name):
        return None

    monkeypatch.setattr(main, "load_chapter", fake_load_chapter)
    monkeypatch.setattr(main, "get_chapter_by_name", no_chapter)
    monkeypatch.setattr(main, "create_transcriber", lambda: transcriber)
    return TestClient(main.app).websocket_connect("/ws/live/s1?subject=History&chapter_name=Stone%20Age")


def test_ws_streaming_moves_board_on_interim_transcripts(monkeypatch):
    fake = FakeTranscriber([
        Transcript("ab hum", False),
        Transcript("ab hum mesolithic padhenge", False),
        Transcript("ab hum mesolithic padhenge", True),
        Transcript("rajasthan ke bagor mein", False),
    ])
    with connect(monkeypatch, fake) as ws:
        assert ws.receive_json()["asr"] == "stream"
        ws.send_json({"action": "audio_start", "sample_rate": 48000})

        frame = b"\x01\x00" * 800
        ws.send_bytes(frame)
        assert ws.receive_json() == {"action": "transcript", "text": "ab hum", "final": False}

        ws.send_bytes(frame)                                   # still an interim transcript
        show = ws.receive_json()
        assert (show["action"], show["topic_id"], show["beat_id"]) == ("show", T1, "b1")
        assert ws.receive_json()["final"] is False

        ws.send_bytes(frame)                                   # final of the same sentence: no second show
        assert ws.receive_json() == {"action": "transcript", "text": "ab hum mesolithic padhenge", "final": True}

        ws.send_bytes(frame)
        assert ws.receive_json() == {"action": "beat", "topic_id": T1, "beat_id": "b2"}
        assert ws.receive_json()["action"] == "transcript"

        ws.send_json({"action": "audio_stop"})
        ws.send_text("ping")
        assert ws.receive_json() == {"action": "pong"}

    assert fake.seen["sample_rate"] == 48000
    assert fake.seen["frames"] == 4
    assert "बागोर" in fake.seen["hints"]


def test_ws_tells_board_to_fall_back_when_provider_fails(monkeypatch):
    with connect(monkeypatch, FakeTranscriber([], fail_after=0)) as ws:
        ws.receive_json()
        ws.send_json({"action": "audio_start"})
        ws.send_bytes(b"\x00\x00")
        msg = ws.receive_json()
        assert (msg["action"], msg["message"]) == ("asr_fallback", "quota exceeded")
        # the old text path still works on the same connection
        ws.send_text("our next topic is major sites so listen")
        assert ws.receive_json()["topic_id"] == T2


def test_ws_audio_start_without_provider_asks_for_fallback(monkeypatch):
    with connect(monkeypatch, None) as ws:
        assert ws.receive_json()["asr"] == "chunk"
        ws.send_json({"action": "audio_start"})
        assert ws.receive_json()["action"] == "asr_fallback"
