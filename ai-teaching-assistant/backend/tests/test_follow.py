"""Following the teacher without announcements, and revealing a beat piece by piece (demo chapter)."""

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.live.beats import build_beat_index, ensure_parts
from app.live.follow import Follower, revealed_for
from app.live.matcher_v2 import ChapterState, build_topic_patterns
from app.prep.storyboard import normalize_storyboard

DEMO = json.loads((Path(__file__).parent.parent / "scripts" / "demo_chapter.json").read_text(encoding="utf-8"))
SITES, TOWN, TRADE = "demo-major-sites", "demo-town-planning", "demo-trade"


def make_state() -> ChapterState:
    topics   = DEMO["topics"]
    metadata = [{"topic_id": t["topic_id"], "topic_slug": t["topic_id"], "topic_text": t["topic_text"],
                 "order_index": i} for i, t in enumerate(topics)]
    aliases  = {t["topic_id"]: t["aliases"] for t in topics}
    content  = {t["topic_id"]: {"assets": [], "summary": {}, "storyboard": ensure_parts(t["storyboard"])}
                for t in topics}
    return ChapterState(
        subject="History", chapter_name="Demo", matrix=np.zeros((3, 4), dtype=np.float32),
        metadata=metadata, aliases=aliases, topic_patterns=build_topic_patterns(metadata, aliases),
        content=content, beat_index={t: build_beat_index(c["storyboard"]) for t, c in content.items()},
    )


@pytest.fixture
def cls():
    state = make_state()
    return state, Follower(state)


def say(follower, text, final=True, now=0.0):
    return [(e.kind, e.result.topic_id if e.kind == "show" else e.beat_id, e.latest)
            for e in follower.on_transcript(text, final, now)]


# ── parts ────────────────────────────────────────────────────────────────────

def test_parts_are_derived_for_places_events_and_rows():
    beats = ensure_parts(DEMO["topics"][0]["storyboard"])["beats"]
    assert beats[0]["parts"][1] == ["mohenjo-daro", "mohenjodaro", "mohenjo daro"]
    assert beats[1]["parts"][0] == ["1921", "harappa"]
    assert beats[2]["parts"][2] == ["lothal"]
    assert beats[3]["parts"] == [[], [], [], []]          # facts have no obvious key → visible from the start


def test_normalize_keeps_part_keys_lined_up_when_an_element_is_dropped():
    raw = {"beats": [{"type": "map", "title": "Sites", "triggers": ["sites"],
                      "parts": [["ravi"], ["nowhere"], ["dockyard", "लोथल"]],
                      "data": {"places": [{"name": "Harappa", "lat": 30.6, "lng": 72.9},
                                          {"name": "Bad", "lat": 0, "lng": 0},
                                          {"name": "Lothal", "lat": 22.5, "lng": 72.2}]}}]}
    beat = normalize_storyboard(raw, set())["beats"][0]
    assert [p["name"] for p in beat["data"]["places"]] == ["Harappa", "Lothal"]
    assert beat["parts"] == [["ravi", "harappa"], ["dockyard", "लोथल", "lothal"]]


# ── following without announcements ──────────────────────────────────────────

def test_one_stray_word_does_not_change_topic_but_two_do(cls):
    state, f = cls
    assert say(f, "yahan ek dockyard tha") == []                       # one word: not enough
    assert state.current_topic_id is None
    events = say(f, "harappa ki khoj 1921 mein daya ram sahni ne ki", now=1.0)
    assert events[0] == ("show", SITES, None)                          # no "ab hum…" needed
    assert state.current_beat_id == "b2"                               # and straight to the timeline


def test_topic_name_alone_is_enough(cls):
    state, f = cls
    assert say(f, "town planning bahut advanced thi")[0] == ("show", TOWN, None)


def test_talk_drifting_to_another_topic_switches_the_board(cls):
    state, f = cls
    say(f, "ab hum major sites padhenge")
    assert say(f, "kalibangan rajasthan mein hai", now=2.0) == [("reveal", "b1", 2), ("reveal", "b2", 2), ("reveal", "b3", 3)]   # pin, event and row
    events = say(f, "vyapar ke liye lapis lazuli afghanistan se aata tha", now=5.0)
    assert events[0] == ("show", TRADE, None)
    assert state.current_beat_id == "b2"                               # "lapis lazuli" lives in beat 2


def test_shared_words_are_not_evidence_for_another_topic(cls):
    state, f = cls
    say(f, "ab hum major sites padhenge")
    # Lothal and Mohenjo-daro are also on the Trade map — they must not pull the board there
    say(f, "lothal aur mohenjo-daro dono bade shehar the", now=1.0)
    assert state.current_topic_id == SITES


def test_old_words_stop_counting(cls):
    state, f = cls
    say(f, "copper ka use hota tha", now=0.0)
    say(f, "weights bhi the", now=60.0)                                # a minute later
    assert state.current_topic_id is None


# ── revealing piece by piece ─────────────────────────────────────────────────

def test_map_pins_drop_as_places_are_named(cls):
    state, f = cls
    assert say(f, "ab hum major sites padhenge") == [("show", SITES, None)]
    assert revealed_for(state, SITES)["b1"] == []                      # empty map to start with

    assert say(f, "sabse pehle harappa", now=1.0) == [("reveal", "b1", 0), ("reveal", "b2", 0), ("reveal", "b3", 0)]
    assert say(f, "phir gujarat mein dholavira", now=2.0)[0] == ("reveal", "b1", 4)
    assert revealed_for(state, SITES)["b1"] == [0, 4]
    assert state.current_beat_id == "b1"                               # a place name keeps the map up


def test_interim_transcripts_reveal_each_element_once(cls):
    state, f = cls
    say(f, "ab hum major sites padhenge")
    seen = []
    for text in ["harappa", "harappa aur", "harappa aur rakhigarhi", "harappa aur rakhigarhi haryana mein"]:
        seen += [e for e in say(f, text, final=False, now=1.0) if e[1] == "b1"]
    assert seen == [("reveal", "b1", 0), ("reveal", "b1", 3)]


def test_a_year_opens_the_timeline_at_that_event(cls):
    state, f = cls
    say(f, "ab hum major sites padhenge")
    events = say(f, "1922 mein banerji ne khoj ki", now=1.0)
    assert ("beat", "b2", None) in events and ("reveal", "b2", 1) in events
    assert revealed_for(state, SITES)["b2"] == [1]


def test_shared_site_name_does_not_decide_the_beat_but_the_words_around_it_do(cls):
    state, f = cls
    say(f, "ab hum major sites padhenge")
    say(f, "mohenjodaro sindh mein hai", now=1.0)                      # on the map, timeline and table
    assert state.current_beat_id == "b1"
    say(f, "harappa ki khoj 1921 mein hui aur 1922 mein mohenjodaro", now=2.0)
    assert state.current_beat_id == "b2"                               # years and "khoj" → timeline
    say(f, "mohenjodaro ka great bath bahut famous hai", now=3.0)
    assert state.current_beat_id == "b3"                               # "great bath" → table


# ── over the WebSocket ───────────────────────────────────────────────────────

def test_ws_sends_reveals_and_tapping_a_beat_shows_all_of_it(monkeypatch):
    import app.main as main
    state = make_state()

    async def load(subject, chapter_name):
        return state

    async def no_chapter(subject, chapter_name):
        return None

    monkeypatch.setattr(main, "load_chapter", load)
    monkeypatch.setattr(main, "get_chapter_by_name", no_chapter)
    monkeypatch.setattr(main, "create_transcriber", lambda: None)

    with TestClient(main.app).websocket_connect("/ws/live/s1?subject=History&chapter_name=Demo") as ws:
        ready = ws.receive_json()
        assert ready["topics"][0]["storyboard"]["beats"][0]["parts"][0] == ["harappa"]

        ws.send_text("ab hum major sites padhenge")
        show = ws.receive_json()
        assert show["revealed"] == {"b1": [], "b2": [], "b3": [], "b4": [0, 1, 2, 3]}

        ws.send_text("lothal gujarat mein hai")
        assert ws.receive_json() == {"action": "reveal", "topic_id": SITES, "beat_id": "b1", "parts": [5], "latest": 5}
        assert ws.receive_json()["beat_id"] == "b2"                    # its timeline event…
        assert ws.receive_json()["beat_id"] == "b3"                    # …and table row are ready too

        ws.send_json({"action": "force_beat", "beat_id": "b2"})
        assert ws.receive_json() == {"action": "reveal", "topic_id": SITES, "beat_id": "b2",
                                     "parts": [0, 1, 2, 3, 4], "latest": None}


# ── names spoken in Hindi script ─────────────────────────────────────────────

def test_sound_keys_match_names_across_scripts_but_not_ordinary_words():
    from app.live.sounds import same_word, sound
    same = [("लोथल", "lothal"), ("हड़प्पा", "harappa"), ("मोहनजोदड़ो", "mohenjodaro"), ("खेतड़ी", "khetri"),
            ("मेसोपोटामिया", "mesopotamia"), ("शोर्तुगई", "shortughai"), ("बदख्शां", "badakhshan"), ("रावी", "ravi")]
    different = [("तीन", "tin"), ("डरना", "drain"), ("कपड़ा", "copper"), ("सालों", "seals"), ("गली", "gold")]
    assert all(same_word(sound(a), sound(b)) for a, b in same)
    assert not any(same_word(sound(a), sound(b)) for a, b in different)


def test_devanagari_transcript_reveals_elements_that_only_have_english_names(cls):
    state, f = cls
    assert say(f, "इनका व्यापार मेसोपोटामिया तक होता था")[0] == ("show", TRADE, None)
    assert say(f, "गुजरात में लोथल का बंदरगाह था", now=2.0) == [("reveal", "b1", 0)]
    assert say(f, "अफगानिस्तान में शोर्तुगई नाम की चौकी थी", now=4.0) == [("reveal", "b1", 2)]
    assert say(f, "वहां तीन रास्ते थे", now=6.0) == []                 # "तीन" must not reveal the Tin row


def test_one_word_matching_two_spellings_is_still_one_piece_of_evidence(cls):
    state, f = cls
    assert say(f, "हड़प्पा के लोग सिर्फ खेती नहीं करते थे") == []       # trigger "हड़प्पा" + "harappa" by sound
    assert state.current_topic_id is None


# ── demo chapters and the browser mic ────────────────────────────────────────

def test_every_demo_chapter_is_a_valid_storyboard():
    from app.live.beats import beat_elements
    folder = Path(__file__).parent.parent / "scripts" / "demo_chapters"
    files = list(folder.glob("*.json"))
    assert files
    for f in files:
        chapter = json.loads(f.read_text(encoding="utf-8"))
        for topic in chapter["topics"]:
            raw = topic["storyboard"]
            clean = normalize_storyboard(raw, set())
            assert [b["data"] for b in clean["beats"]] == [b["data"] for b in raw["beats"]], (f.name, topic["topic_text"])
            assert all(len(b["parts"]) == len(beat_elements(b)) for b in raw["beats"]), (f.name, topic["topic_text"])


def test_ws_follows_speech_recognised_in_the_browser(monkeypatch):
    import app.main as main
    state = make_state()

    async def load(subject, chapter_name):
        return state

    async def no_chapter(subject, chapter_name):
        return None

    monkeypatch.setattr(main, "load_chapter", load)
    monkeypatch.setattr(main, "get_chapter_by_name", no_chapter)
    monkeypatch.setattr(main, "create_transcriber", lambda: None)
    monkeypatch.setattr(main, "FALLBACK_ASR", "browser")

    with TestClient(main.app).websocket_connect("/ws/live/s1?subject=History&chapter_name=Demo") as ws:
        assert ws.receive_json()["asr"] == "browser"
        ws.send_json({"action": "speech", "text": "town planning", "final": False})      # interim result
        assert ws.receive_json()["topic_id"] == TOWN
        ws.send_json({"action": "speech", "text": "town planning mein drainage", "final": True})
        assert ws.receive_json() == {"action": "reveal", "topic_id": TOWN, "beat_id": "b1", "parts": [2], "latest": 2}
