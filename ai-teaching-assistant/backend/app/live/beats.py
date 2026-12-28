"""
app/live/beats.py
──────────────────
Storyboard "beats" and their "parts" — the live side.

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


MAX_PART_KEYS = 8


def beat_elements(beat: dict) -> list:
    """The pieces of a beat that are revealed one by one (pins, events, rows, steps, facts)."""
    data = beat.get("data") or {}
    field = {"key_facts": "points", "timeline": "events", "map": "places",
             "compare": "rows", "flow": "steps"}.get(beat.get("type"))
    return data.get(field) or [] if field else []


def clean_keys(keys, limit: Optional[int] = MAX_PART_KEYS, whole: bool = False) -> list[str]:
    """Lower-case, de-duplicate, drop very short words; add the unhyphenated spelling of a name."""
    out: list[str] = []
    for key in keys if isinstance(keys, (list, tuple)) else []:
        if key is None or isinstance(key, (dict, list)):
            continue
        key = " ".join(unicodedata.normalize("NFC", str(key)).lower().split())
        # "Ur (Mesopotamia)" → "ur", "mesopotamia"
        variants = [v.strip() for v in re.split(r"[()]", key)] if "(" in key else [key]
        if whole and "(" in key:
            variants.insert(0, " ".join(re.sub(r"[()]", " ", key).split()))
        variants += [f(v) for v in list(variants) if "-" in v
                     for f in (lambda x: x.replace("-", ""), lambda x: x.replace("-", " "))]
        for v in variants:
            if len(v) >= 3 and v not in out:
                out.append(v)
    return out if limit is None else out[:limit]


def auto_keys(beat_type: str, element) -> list[str]:
    """Words that obviously name an element: a place's name, an event's year and title, a row's first cell."""
    if beat_type == "map":
        return [element.get("name") or ""]
    if beat_type == "timeline":
        label = str(element.get("label", ""))
        year  = re.match(r"\d{3,4}", label)
        return [label, year.group(0) if year else "", element.get("title", "")]
    if beat_type == "compare":
        return [element[0]] if element else []
    if beat_type == "flow":
        return [element.get("title", "")]
    return []


def ensure_parts(storyboard: Optional[dict]) -> Optional[dict]:
    """
    Give every beat a `parts` list: for each element, the words that reveal it.

    Keys written by the storyboard builder are kept and the obvious ones are
    added, so storyboards saved before parts existed still reveal step by step. An element with no keys is
    simply visible from the start.
    """
    if not storyboard:
        return storyboard
    beats = []
    for beat in storyboard.get("beats", []):
        elements = beat_elements(beat)
        parts = beat.get("parts")
        if not isinstance(parts, list) or len(parts) != len(elements):
            parts = [[] for _ in elements]
        merged = [
            clean_keys(list(keys if isinstance(keys, list) else []) + auto_keys(beat["type"], el))
            for keys, el in zip(parts, elements)
        ]
        beats.append({**beat, "parts": merged})
    return {**storyboard, "beats": beats}


def compile_phrase(phrase: str) -> re.Pattern:
    """
    Whole-word, case-insensitive match that also works for Devanagari.

    `\\b` is unreliable for Hindi because vowel signs (matras) are not word
    characters, so the boundary is spelt out: no letter, digit or Devanagari
    sign on either side ("सेन" must not match inside "सेना"). A Hindi plural
    ending is allowed ("मुहर" matches "मुहरें"). Inner whitespace is flexible.
    """
    parts = [re.escape(p) for p in phrase.split()]
    plural = r"(?:ों|ें|ओं|एं)?" if re.search(r"[ऀ-ॿ]$", phrase) else ""
    return re.compile(r"(?<![\wऀ-ॿ])" + r"\s+".join(parts) + plural + r"(?![\wऀ-ॿ])", re.IGNORECASE)


def build_beat_index(storyboard: Optional[dict]) -> list[BeatTrigger]:
    """Precompile every trigger of a storyboard. Called once per topic at chapter load."""
    index: list[BeatTrigger] = []
    for beat in (storyboard or {}).get("beats", []):
        for phrase in beat.get("triggers", []):
            phrase = unicodedata.normalize("NFC", str(phrase)).strip().lower()
            if len(phrase) < 3:
                continue
            index.append(BeatTrigger(beat["id"], phrase, compile_phrase(phrase)))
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
    storyboard = ensure_parts(storyboard)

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
