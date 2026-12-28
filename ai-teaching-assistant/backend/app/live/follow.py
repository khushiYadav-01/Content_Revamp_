"""
app/live/follow.py
───────────────────
Follows the teacher through the storyboard, like an explainer video follows
its narration.

Every transcript (interim or final) is scanned for words the chapter knows:

  * topic names            → evidence for that topic
  * a beat's trigger words → that beat
  * an element's keys      → that element (a map pin, a timeline event, a table
                             row, a step, a fact) is REVEALED

So the board builds up piece by piece as things are said, moves to another
beat when the talk moves there, and changes topic without being told to when
the teacher is clearly talking about another topic. An explicit announcement
("ab hum X padhenge") still switches at once.

Pure Python — no model, no DB — so it is cheap enough to run on every interim
transcript and can be tested on its own.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Optional

from app.live import matcher_v2
from app.live.beats import beat_elements, compile_phrase, clean_keys
from app.live.sounds import has_devanagari, phrase_sounds, same_word, sound, words_with_ends
from app.live.matcher_v2 import (
    ChapterState, MatchResult,
    add_transcript_chunk, find_topic_announcement, match_window, set_topic,
)

EVIDENCE_WINDOW_SECONDS = 15.0   # how long a spoken word counts as evidence for its topic
SWITCH_SCORE            = 2      # evidence needed to change topic unannounced
NAME_WEIGHT             = 2      # saying a topic's name is worth two ordinary words


@dataclass(frozen=True)
class Entry:
    phrase:   str
    topic_id: str
    beat_id:  Optional[str]      # None for a topic name
    part:     Optional[int]      # index of the element this phrase reveals, if any
    weight:   int


@dataclass
class Event:
    kind:    str                              # "show" | "beat" | "reveal"
    result:  Optional[MatchResult] = None     # show
    beat_id: Optional[str] = None             # beat, reveal
    parts:   Optional[list[int]] = None       # reveal: everything now visible in that beat
    latest:  Optional[int] = None             # reveal: the element just spoken about


# ── Reveal state ──────────────────────────────────────────────────────────────

def _beats(state: ChapterState, topic_id: Optional[str]) -> list[dict]:
    board = state.content.get(topic_id or "", {}).get("storyboard")
    return board["beats"] if board else []


def revealed_parts(state: ChapterState, topic_id: str, beat: dict) -> set[int]:
    """Revealed elements of a beat. Elements that have no keys are visible from the start."""
    key = (topic_id, beat["id"])
    if key not in state.revealed:
        parts = beat.get("parts")
        if parts is None:                    # storyboard without parts: nothing is held back
            parts = [[] for _ in beat_elements(beat)]
        state.revealed[key] = {i for i, keys in enumerate(parts) if not keys}
    return state.revealed[key]


def revealed_for(state: ChapterState, topic_id: str) -> dict[str, list[int]]:
    """{beat_id: [revealed indexes]} for a topic — sent with "show"."""
    return {b["id"]: sorted(revealed_parts(state, topic_id, b)) for b in _beats(state, topic_id)}


def reveal_all(state: ChapterState, beat_id: Optional[str]) -> Optional[Event]:
    """Teacher picked this beat by hand: show all of it."""
    topic_id = state.current_topic_id
    beat = next((b for b in _beats(state, topic_id) if b["id"] == beat_id), None)
    if not beat:
        return None
    shown = revealed_parts(state, topic_id, beat)
    shown.update(range(len(beat_elements(beat))))
    return Event("reveal", beat_id=beat["id"], parts=sorted(shown))


# ── Follower ──────────────────────────────────────────────────────────────────

class Follower:
    """One per class. Feed it transcripts; it returns what should change on the board."""

    def __init__(self, state: ChapterState) -> None:
        self.state = state
        self._patterns: dict[str, object] = {}
        self._sounds: dict[str, list] = {}
        self._entries: list[Entry] = []
        self._phrase_topics: dict[str, set[str]] = {}

        for topic in state.metadata:
            tid = topic["topic_id"]
            for name in clean_keys([topic["topic_text"], *state.aliases.get(tid, [])]):
                self._add(Entry(name, tid, None, None, NAME_WEIGHT))
            for beat in _beats(state, tid):
                for trigger in clean_keys(beat.get("triggers", [])):
                    self._add(Entry(trigger, tid, beat["id"], None, 1))
                for index, keys in enumerate(beat.get("parts", [])):
                    for key in keys:
                        self._add(Entry(key, tid, beat["id"], index, 1))

        self._recent: dict[str, float] = {}   # phrase → when it was last heard
        self._announced = False               # a topic was announced in the sentence being spoken
        self._consumed  = 0                   # characters of that sentence already acted on

    def _add(self, entry: Entry) -> None:
        self._entries.append(entry)
        self._phrase_topics.setdefault(entry.phrase, set()).add(entry.topic_id)
        if entry.phrase not in self._patterns:
            self._patterns[entry.phrase] = compile_phrase(entry.phrase)
            if not has_devanagari(entry.phrase):
                # English-spelt phrase: also recognise it when the transcript has it in Devanagari
                self._sounds[entry.phrase] = phrase_sounds(entry.phrase)

    def _heard_by_sound(self, tail: str) -> dict[str, int]:
        """{phrase: end offset} for English-spelt phrases spoken in Devanagari ("लोथल" → "lothal")."""
        if not has_devanagari(tail):
            return {}
        words = words_with_ends(tail)
        keys  = [sound(w) if has_devanagari(w) else None for w, _ in words]
        found: dict[str, int] = {}
        for phrase, want in self._sounds.items():
            n = len(want)
            for i in range(len(words) - n + 1):
                got = keys[i:i + n]
                if all(g is not None and same_word(g, w) for g, w in zip(got, want)):
                    found[phrase] = words[i + n - 1][1]
        return found

    def reset(self) -> None:
        self._recent.clear()
        self._announced, self._consumed = False, 0

    # ── evidence ─────────────────────────────────────────────────────────────

    def _score(self, topic_id: Optional[str]) -> int:
        """Evidence for a topic: recently heard phrases that belong to this topic only."""
        if not topic_id:
            return 0
        best: dict[str, int] = {}
        for e in self._entries:
            if e.topic_id == topic_id and e.phrase in self._recent \
                    and self._phrase_topics[e.phrase] == {topic_id}:
                best[e.phrase] = max(best.get(e.phrase, 0), e.weight)
        return sum(best.values())

    def _spoken_now(self, hits: list[tuple[Entry, int]]) -> dict[str, int]:
        """Evidence per topic inside the piece of speech being heard right now."""
        words: dict[tuple[str, int], int] = {}
        for e, end in hits:
            if self._phrase_topics[e.phrase] == {e.topic_id}:
                words[(e.topic_id, end)] = max(words.get((e.topic_id, end), 0), e.weight)
        totals: dict[str, int] = {}
        for (topic_id, _), weight in words.items():
            totals[topic_id] = totals.get(topic_id, 0) + weight
        return totals

    def _evidence_switch(self, hits: list[tuple[Entry, int]]) -> Optional[str]:
        """The topic the teacher has clearly moved to, if any."""
        current = self.state.current_topic_id

        # A sentence that is plainly about another topic switches at once, whatever was said before it.
        now = self._spoken_now(hits)
        others = {t: n for t, n in now.items() if t != current}
        if others:
            best = max(others, key=others.get)
            if others[best] >= SWITCH_SCORE and others[best] > now.get(current, 0):
                return best

        # Otherwise: evidence gathered over the last few sentences.
        scores = {t["topic_id"]: self._score(t["topic_id"])
                  for t in self.state.metadata if t["topic_id"] != current}
        if not scores:
            return None
        best = max(scores, key=scores.get)
        if scores[best] >= SWITCH_SCORE and scores[best] > self._score(current):
            return best
        return None

    # ── main entry ───────────────────────────────────────────────────────────

    def on_transcript(self, text: str, final: bool, now: float) -> list[Event]:
        """
        Apply one interim or final transcript. With streaming ASR the same
        sentence arrives many times as it grows; `_consumed` and the reveal
        sets make sure each spoken thing acts once.
        """
        state = self.state
        events: list[Event] = []
        text = unicodedata.normalize("NFC", text).lower().strip()

        # 1. Explicit announcement — switches at once.
        if text and not self._announced:
            found = find_topic_announcement(text, state)
            if found:
                topic_id, end = found
                self._announced, self._consumed = True, end
                self._recent.clear()
                if topic_id != state.current_topic_id:
                    events.append(Event("show", result=set_topic(state, topic_id, "keyword_trigger")))

        # 2. What was said (after anything already acted on).
        tail = text[self._consumed:]
        hits: list[tuple[Entry, int]] = []
        by_sound = self._heard_by_sound(tail)
        spoken: dict[tuple[str, int], str] = {}
        for entry in self._entries:
            last = by_sound.get(entry.phrase, -1)
            for m in self._patterns[entry.phrase].finditer(tail):
                last = max(last, m.end())
            if last >= 0:
                hits.append((entry, last))
                # One spoken word is one piece of evidence, even when it matches two
                # spellings of the same name ("हड़प्पा" and, by sound, "harappa").
                if spoken.setdefault((entry.topic_id, last), entry.phrase) == entry.phrase:
                    self._recent[entry.phrase] = now
        self._recent = {p: t for p, t in self._recent.items() if now - t <= EVIDENCE_WINDOW_SECONDS}

        # 3. No announcement, but the talk has clearly moved to another topic.
        if not self._announced:
            target = self._evidence_switch(hits)
            if target:
                events.append(Event("show", result=set_topic(state, target, "evidence")))
                self._consumed = len(text)       # these words have done their job
                self._recent.clear()             # and must not pull the board back

        # Optional semantic fallback on finished sentences (runs the embedding model).
        if final and text and not events and matcher_v2.EMBEDDING_FALLBACK_ENABLED:
            result = match_window(state, add_transcript_chunk(state, text))
            if result.action == "show":
                events.append(Event("show", result=result))

        # 4. Within the topic on screen: reveal what was named, and follow to its beat.
        topic_id = state.current_topic_id
        mine = [(e, end) for e, end in hits if e.topic_id == topic_id and e.beat_id]
        if mine:
            events.extend(self._follow_beat(mine))
            events.extend(self._reveal(topic_id, mine))

        if final:
            self._announced, self._consumed = False, 0
        return events

    def _follow_beat(self, mine: list[tuple[Entry, int]]) -> list[Event]:
        """
        Move to the beat this piece of speech is about: the one most of its
        words belong to. A name that several beats share (a site on the map, in
        the timeline and in the table) does not move the board by itself; the
        words around it ("1921", "khoj" / "great bath") decide.
        """
        state = self.state
        words: dict[str, set[str]] = {}
        last:  dict[str, int] = {}
        for entry, end in mine:
            words.setdefault(entry.beat_id, set()).add(entry.phrase)
            last[entry.beat_id] = max(last.get(entry.beat_id, 0), end)

        best = max(words, key=lambda b: (len(words[b]), last[b]))
        if len(words[best]) <= len(words.get(state.current_beat_id, ())):
            return []                              # the beat on screen explains it just as well
        state.current_beat_id = best
        return [Event("beat", beat_id=best)]

    def _reveal(self, topic_id: str, mine: list[tuple[Entry, int]]) -> list[Event]:
        """Reveal every element that was named, in whichever beat of this topic it lives."""
        events: list[Event] = []
        by_beat = {b["id"]: b for b in _beats(self.state, topic_id)}
        newest: dict[str, tuple[int, int]] = {}          # beat_id → (end, part) of latest new element
        for entry, end in mine:
            if entry.part is None:
                continue
            shown = revealed_parts(self.state, topic_id, by_beat[entry.beat_id])
            if entry.part not in shown:
                shown.add(entry.part)
                if entry.beat_id not in newest or end > newest[entry.beat_id][0]:
                    newest[entry.beat_id] = (end, entry.part)
        for beat_id, (_, part) in newest.items():
            shown = revealed_parts(self.state, topic_id, by_beat[beat_id])
            events.append(Event("reveal", beat_id=beat_id, parts=sorted(shown), latest=part))
        return events
