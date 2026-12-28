"""Things that went wrong in testing: revised and unfinished sentences, hand overrides, odd input."""

import json
import time
from pathlib import Path

import numpy as np
import pytest

from app.live.beats import build_beat_index, clean_keys, ensure_parts
from app.live.follow import Follower
from app.live.matcher_v2 import ChapterState, build_topic_patterns, first_beat_id, force_beat, force_topic
from app.prep.storyboard import normalize_storyboard

CHAPTER = json.loads((Path(__file__).parent.parent / "scripts" / "demo_chapters" / "revolt_of_1857.json")
                     .read_text(encoding="utf-8"))
CAUSES, LEADERS, FAILURE, RESULTS = "r1857-causes", "r1857-leaders", "r1857-failure", "r1857-consequences"


@pytest.fixture
def cls():
    topics   = CHAPTER["topics"]
    metadata = [{"topic_id": t["topic_id"], "topic_slug": t["topic_id"], "topic_text": t["topic_text"],
                 "order_index": i} for i, t in enumerate(topics)]
    aliases  = {t["topic_id"]: t["aliases"] for t in topics}
    content  = {t["topic_id"]: {"assets": [], "summary": {}, "storyboard": ensure_parts(t["storyboard"])}
                for t in topics}
    state = ChapterState(
        subject="History", chapter_name="1857", matrix=np.zeros((len(topics), 4), dtype=np.float32),
        metadata=metadata, aliases=aliases, topic_patterns=build_topic_patterns(metadata, aliases),
        content=content, beat_index={t: build_beat_index(c["storyboard"]) for t, c in content.items()},
    )
    return state, Follower(state)


def say(follower, text, final=True):
    return [(e.kind, e.result.topic_id if e.kind == "show" else e.beat_id)
            for e in follower.on_transcript(text, final, 0.0)]


# ── the teacher's own choice is not undone by the sentence still being spoken ──

def test_topic_picked_by_hand_survives_the_next_interim(cls):
    state, f = cls
    assert say(f, "ab hum major causes padhenge", final=False) == [("show", CAUSES)]
    force_topic(state, LEADERS); f.reset()
    assert say(f, "ab hum major causes padhenge aur", final=False) == []
    assert state.current_topic_id == LEADERS


def test_beat_picked_by_hand_survives_the_next_interim(cls):
    state, f = cls
    force_topic(state, LEADERS)
    assert ("beat", "b4") in say(f, "nana saheb aur tantia tope kanpur mein", final=False)
    force_beat(state, "b2"); f.hold()
    assert say(f, "nana saheb aur tantia tope kanpur mein the", final=False) == []
    assert state.current_beat_id == "b2"


# ── sentences that are revised, or never finished ─────────────────────────────

def test_a_sentence_without_a_final_does_not_block_the_next_one(cls):
    _, f = cls
    say(f, "ab hum major causes padhenge", final=False)
    assert say(f, "ab hum consequences padhenge", final=False) == [("show", RESULTS)]


def test_words_are_not_lost_when_the_recogniser_revises_the_sentence(cls):
    _, f = cls
    say(f, "ab hum aaj ki class mein major causes padhenge", final=False)
    events = say(f, "ab hum major causes padhenge enfield kartoos")
    assert ("reveal", "b4") in events


def test_a_second_announcement_in_the_same_sentence_wins(cls):
    state, f = cls
    say(f, "ab hum major causes padhenge", final=False)
    assert say(f, "ab hum major causes padhenge theek hai ab hum consequences padhenge") == [("show", RESULTS)]
    f2_state, f2 = state, f
    force_topic(f2_state, LEADERS); f2.reset()
    assert say(f2, "major causes ki baat ho gayi, ab hum consequences padhenge") == [("show", RESULTS)]


def test_a_long_sentence_can_move_on_to_another_visual(cls):
    state, f = cls
    force_topic(state, LEADERS)
    start = "kanpur mein nana saheb aur tantia tope, lucknow mein hazrat mahal, jhansi mein lakshmibai"
    say(f, start, final=False)
    assert state.current_beat_id == "b4"
    say(f, start + " ab dates dekhte hain 10 may ko aur 11 may ko bahadur shah", final=False)
    assert state.current_beat_id == "b2"


# ── evidence ──────────────────────────────────────────────────────────────────

def test_one_name_is_one_piece_of_evidence_even_if_a_shorter_key_sits_inside_it(cls):
    state, f = cls
    force_topic(state, CAUSES)
    assert say(f, "birjis qadr ka naam") == []            # keys "birjis" and "birjis qadr"
    assert state.current_topic_id == CAUSES


def test_every_alias_of_a_topic_counts_not_only_the_first_eight(cls):
    _, f = cls
    assert say(f, "nature of the revolt kya tha") == [("show", RESULTS)]
    assert clean_keys(["Causes (Political, Economic)"], limit=None, whole=True)[0] == "causes political, economic"


def test_devanagari_digits_and_short_words_inside_names(cls):
    state, f = cls
    force_topic(state, CAUSES)
    assert ("reveal", "b2") in say(f, "सतारा १८४८ में")
    force_topic(state, LEADERS); f.reset()
    assert any(kind == "reveal" for kind, _ in say(f, "बहादुर शाह को बादशाह बनाया"))


def test_a_long_sentence_stays_cheap(cls):
    _, f = cls
    words = ("yeh ek lamba vakya hai jisme koi khaas shabd nahi hai aur teacher bolte ja rahe hain " * 12).split()
    began = time.perf_counter()
    for n in range(1, len(words) + 1):
        f.on_transcript(" ".join(words[:n]), False, 0.0)
    assert time.perf_counter() - began < 5          # was over 30 s


# ── odd input ─────────────────────────────────────────────────────────────────

def test_storyboard_cleaners_survive_fields_of_the_wrong_type():
    good = {"type": "key_facts", "title": "Facts", "triggers": ["facts"], "data": {"points": ["one fact", "two facts"]}}
    for bad in ({"points": None}, {"points": 5}, {"points": "hello"}):
        board = normalize_storyboard({"beats": [{**good, "data": bad}, good]}, set())
        assert [b["title"] for b in board["beats"]] == ["Facts"]
    for data in ({"columns": 5, "rows": None}, {"columns": ["a", "b"], "rows": None}):
        board = normalize_storyboard({"beats": [{"type": "compare", "title": "T", "data": data}, good]}, set())
        assert len(board["beats"]) == 1


def test_keys_ignore_nulls_and_empty_storyboards_do_not_crash(cls):
    state, _ = cls
    assert clean_keys([None, 5, "Kanpur", ["x"]]) == ["kanpur"]
    state.content[CAUSES]["storyboard"] = {"version": 2, "beats": []}
    assert first_beat_id(state, CAUSES) is None


def test_ws_treats_a_bare_number_as_speech_not_as_a_control_message(cls, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    state, _ = cls

    async def load(subject, chapter_name):
        return state

    async def no_chapter(subject, chapter_name):
        return None

    monkeypatch.setattr(main, "load_chapter", load)
    monkeypatch.setattr(main, "get_chapter_by_name", no_chapter)
    monkeypatch.setattr(main, "create_transcriber", lambda: None)

    with TestClient(main.app).websocket_connect("/ws/live/s1?subject=History&chapter_name=1857") as ws:
        ws.receive_json()                                  # ready
        for odd in ("1857", "null", '"haan"', "[1, 2]"):   # all valid JSON, none a control message
            ws.send_text(odd)
            assert ws.receive_json()["action"] in ("keep", "reveal", "beat", "show")
        ws.send_json({"action": "speech", "text": None, "final": True})
        ws.send_text("ab hum consequences padhenge")
        assert ws.receive_json()["topic_id"] == RESULTS
