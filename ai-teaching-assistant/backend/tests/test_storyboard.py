"""Storyboard normalisation (prep) and beat matching (live) — pure logic, no DB or Gemini."""

from app.live.beats import build_beat_index, match_beat, resolve_storyboard
from app.prep.storyboard import MAX_PER_TYPE, fallback_storyboard, normalize_storyboard


def _facts(triggers, title="Facts"):
    return {"type": "key_facts", "title": title, "triggers": triggers,
            "data": {"points": ["one", "two", "three"]}}


def test_normalize_keeps_valid_beats_and_renumbers_ids():
    raw = {"beats": [
        _facts(["Granary", "great bath"]),
        {"type": "timeline", "title": "Phases", "triggers": ["mature phase"],
         "data": {"events": [{"label": "3300 BCE", "title": "Early"},
                             {"label": "2600 BCE", "title": "Mature", "detail": "cities"}]}},
    ]}
    board = normalize_storyboard(raw, set())
    assert [b["id"] for b in board["beats"]] == ["b1", "b2"]
    assert board["beats"][0]["triggers"] == ["granary", "great bath"]
    assert board["beats"][1]["data"]["events"][0]["detail"] == ""


def test_normalize_drops_malformed_and_unknown_beats():
    raw = {"beats": [
        {"type": "hologram", "data": {}},
        {"type": "key_facts", "data": {"points": ["only one"]}},
        {"type": "compare", "data": {"columns": ["A", "B"], "rows": [["1", "2"], ["ragged"]]}},
        {"type": "map", "data": {"places": [{"name": "Nowhere", "lat": 0, "lng": 0},
                                            {"name": "Bad", "lat": "x", "lng": 5}]}},
        "not a dict",
    ]}
    assert normalize_storyboard(raw, set()) is None
    assert normalize_storyboard({"beats": "nope"}, set()) is None
    assert normalize_storyboard(None, set()) is None


def test_image_beats_need_a_known_asset_and_are_not_repeated():
    raw = {"beats": [
        {"type": "image", "data": {"asset_id": "a1"}},
        {"type": "image", "data": {"asset_id": "a1"}},
        {"type": "image", "data": {"asset_id": "invented"}},
    ]}
    board = normalize_storyboard(raw, {"a1", "a2"})
    assert [b["data"]["asset_id"] for b in board["beats"]] == ["a1"]


def test_variety_limit_per_type():
    raw = {"beats": [_facts([f"word{i}"]) for i in range(5)]}
    assert len(normalize_storyboard(raw, set())["beats"]) == MAX_PER_TYPE


def test_trigger_claimed_by_earlier_beat_is_removed_from_later_one():
    raw = {"beats": [
        _facts(["Lothal", "ab"]),
        {"type": "flow", "triggers": ["lothal", "dockyard"],
         "data": {"steps": [{"title": "a"}, {"title": "b"}]}},
    ]}
    board = normalize_storyboard(raw, set())
    assert board["beats"][0]["triggers"] == ["lothal"]      # "ab" is too short
    assert board["beats"][1]["triggers"] == ["dockyard"]


def test_fallback_uses_key_points_and_top_images():
    assets = [{"id": f"a{i}", "display_config": {"title": f"img {i}"}} for i in range(5)]
    board = fallback_storyboard(["p1", "p2"], assets)
    assert [b["type"] for b in board["beats"]] == ["key_facts", "image", "image"]
    assert fallback_storyboard([], []) is None


BOARD = normalize_storyboard({"beats": [
    _facts(["great bath", "granary", "मोहनजोदड़ो"]),
    {"type": "flow", "triggers": ["bath", "drainage", "लोथल"],
     "data": {"steps": [{"title": "a"}, {"title": "b"}]}},
    {"type": "image", "triggers": ["dancing girl"], "data": {"asset_id": "a1"}},
]}, {"a1"})


def test_match_beat_whole_words_case_insensitive():
    index = build_beat_index(BOARD)
    assert match_beat(index, "Yahan ek bada GRANARY mila tha") == "b1"
    assert match_beat(index, "the drainage system was covered") == "b2"
    assert match_beat(index, "bathroom ka koi sambandh nahi") is None
    assert match_beat(index, "kuch bhi nahi") is None
    assert match_beat(index, "") is None


def test_match_beat_devanagari():
    index = build_beat_index(BOARD)
    assert match_beat(index, "अब हम मोहनजोदड़ो की बात करेंगे") == "b1"
    assert match_beat(index, "गुजरात में लोथल है") == "b2"


def test_match_beat_prefers_last_spoken_then_longer_phrase():
    index = build_beat_index(BOARD)
    assert match_beat(index, "granary ke baad drainage dekho") == "b2"
    assert match_beat(index, "drainage ke baad granary dekho") == "b1"
    assert match_beat(index, "mohenjodaro ka great bath") == "b1"   # not the bare "bath" of b2


def test_resolve_adds_url_and_drops_unapproved_images():
    assets = [{"id": "a1", "cdn_url": None, "source_url": "http://x/1.jpg"}]
    resolved = resolve_storyboard(BOARD, assets)
    assert resolved["beats"][2]["data"]["url"] == "http://x/1.jpg"
    assert "url" not in BOARD["beats"][2]["data"]            # stored copy untouched

    without = resolve_storyboard(BOARD, [])
    assert [b["type"] for b in without["beats"]] == ["key_facts", "flow"]
    assert resolve_storyboard(None, assets) is None
