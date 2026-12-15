"""
app/live/beats.py
──────────────────
Storyboard "beats" — the live side.

A topic's storyboard is an ordered list of beats (key facts, timeline, map,
comparison, flow, image). Each beat carries trigger words. While a topic is on
screen, the newest transcript chunk is scanned for those triggers and the board
moves to the beat the teacher is talking about.

This module is pure Python (no DB, no numpy, no model) so the hot path stays
cheap and it can be unit-tested on its own.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class BeatTrigger:
    beat_id: str
    phrase:  str
    pattern: re.Pattern


def _compile_trigger(phrase: str) -> re.Pattern:
    """
    Whole-word, case-insensitive match that also works for Devanagari.

    `\\b` is unreliable for Hindi because vowel signs (matras) are not word
    characters, so lookarounds on `\\w` are used instead. Inner whitespace is
    flexible so "indus  valley" still matches "indus valley".
    """
    parts = [re.escape(p) for p in phrase.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


def build_beat_index(storyboard: Optional[dict]) -> list[BeatTrigger]:
    """Precompile every trigger of a storyboard. Called once per topic at chapter load."""
    index: list[BeatTrigger] = []
    for beat in (storyboard or {}).get("beats", []):
        for phrase in beat.get("triggers", []):
            phrase = unicodedata.normalize("NFC", str(phrase)).strip().lower()
            if len(phrase) < 3:
                continue
            index.append(BeatTrigger(beat["id"], phrase, _compile_trigger(phrase)))
    return index


def match_beat(index: list[BeatTrigger], text: str) -> Optional[str]:
    """
    Return the beat the teacher most recently referred to in `text`, or None.

    If several triggers match, the one spoken last wins (latest end position);
    a longer phrase breaks ties so "great bath" beats "bath".
    """
    if not index or not text:
        return None
    text = unicodedata.normalize("NFC", text)   # same form as the triggers

    best_key: tuple[int, int] | None = None
    best_beat: Optional[str] = None
    for trig in index:
        last_end = -1
        for m in trig.pattern.finditer(text):
            last_end = m.end()
        if last_end < 0:
            continue
        key = (last_end, len(trig.phrase))
        if best_key is None or key > best_key:
            best_key, best_beat = key, trig.beat_id
    return best_beat


def resolve_storyboard(storyboard: Optional[dict], assets: list[dict]) -> Optional[dict]:
    """
    Prepare a stored storyboard for the board.

    Image beats store only an asset_id; here they get the URL of that asset.
    An image beat whose asset is no longer approved is dropped, so a rejected
    image can never reach the classroom. Returns None if no beat survives.
    """
    if not storyboard:
        return None

    by_id = {str(a.get("id")): a for a in assets}
    beats = []
    for beat in storyboard.get("beats", []):
        if beat.get("type") != "image":
            beats.append(beat)
            continue
        asset = by_id.get(str(beat.get("data", {}).get("asset_id")))
        url = (asset or {}).get("cdn_url") or (asset or {}).get("source_url")
        if not url:
            continue
        beats.append({**beat, "data": {**beat["data"], "url": url}})

    if not beats:
        return None
    return {**storyboard, "beats": beats}
