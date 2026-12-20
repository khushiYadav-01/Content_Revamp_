"""Live WebSocket flow with a storyboard — chapter content is faked, so no DB, Gemini or model is needed."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.live.beats import build_beat_index
from app.live.matcher_v2 import ChapterState

T1, T2 = "topic-meso", "topic-neo"

BOARD = {"version": 1, "beats": [
    {"id": "b1", "type": "key_facts", "title": "Basics", "caption": "", "triggers": ["middle stone age"],
     "data": {"points": ["a", "b"]}},
    {"id": "b2", "type": "map", "title": "Sites", "caption": "", "triggers": ["bagor", "microliths"],
     "data": {"places": [{"name": "Bagor", "lat": 25.36, "lng": 74.37, "note": ""}]}},
]}


@pytest.fixture
def ws(monkeypatch):
    state = ChapterState(
        subject="History", chapter_name="Stone Age",
        matrix=np.zeros((2, 4), dtype=np.float32),
        metadata=[{"topic_id": T1, "topic_slug": "meso", "topic_text": "Mesolithic", "order_index": 0},
                  {"topic_id": T2, "topic_slug": "neo", "topic_text": "Neolithic", "order_index": 1}],
        aliases={T1: [], T2: []},
        content={T1: {"assets": [{"id": "a1", "source_url": "http://x/1.jpg"}],
                      "summary": {"summary": "s"}, "storyboard": BOARD},
                 T2: {"assets": [], "summary": {}, "storyboard": None}},
        beat_index={T1: build_beat_index(BOARD), T2: []},
    )

    async def fake_load_chapter(subject, chapter_name):
        return state

    async def no_chapter(subject, chapter_name):
        return None          # no DB session row → nothing is logged

    monkeypatch.setattr(main, "load_chapter", fake_load_chapter)
    monkeypatch.setattr(main, "get_chapter_by_name", no_chapter)
    monkeypatch.setattr(main, "create_transcriber", lambda: None)   # chunk mode

    client = TestClient(main.app)   # not used as a context manager: lifespan (DB connect) is skipped
    with client.websocket_connect("/ws/live/s1?subject=History&chapter_name=Stone%20Age") as sock:
        yield sock


def test_ready_carries_all_content_for_preloading(ws):
    ready = ws.receive_json()
    assert ready["action"] == "ready"
    assert ready["asr"] == "chunk"
    meso, neo = ready["topics"]
    assert meso["storyboard"]["beats"][1]["id"] == "b2"
    assert meso["assets"][0]["id"] == "a1"
    assert neo["storyboard"] is None


def test_topic_then_beat_follow_the_teacher(ws):
    ws.receive_json()                                            # ready

    ws.send_text("ab hum mesolithic padhenge dhyan se suno")
    show = ws.receive_json()
    assert (show["action"], show["topic_id"], show["beat_id"]) == ("show", T1, "b1")
    assert show["assets"][0]["id"] == "a1"

    ws.send_text("rajasthan ke bagor mein ye mile the")
    assert ws.receive_json() == {"action": "beat", "topic_id": T1, "beat_id": "b2"}

    ws.send_text("bagor ek bahut important site hai")           # same beat → no repeat
    assert ws.receive_json()["action"] == "keep"

    ws.send_text("isko middle stone age bhi kehte hain")
    assert ws.receive_json()["beat_id"] == "b1"


def test_manual_beat_keeps_server_in_step(ws):
    ws.receive_json()
    ws.send_json({"action": "force_topic", "topic_id": T1})
    show = ws.receive_json()
    assert (show["source"], show["beat_id"]) == ("teacher_override", "b1")

    ws.send_json({"action": "force_beat", "beat_id": "b2"})      # teacher taps the map → all of it shows
    assert ws.receive_json() == {"action": "reveal", "topic_id": T1, "beat_id": "b2", "parts": [0], "latest": None}
    ws.send_text("yahan se microliths mile the bahut saare")    # already on b2 → nothing to send
    assert ws.receive_json()["action"] == "keep"


def test_topic_without_storyboard_still_shows(ws):
    ws.receive_json()
    ws.send_text("our next topic is neolithic so listen")
    show = ws.receive_json()
    assert (show["topic_id"], show["beat_id"]) == (T2, None)
