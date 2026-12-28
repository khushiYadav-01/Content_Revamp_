"""
app/live/matcher_v2.py
───────────────────────
Live topic matcher — Keyword trigger (primary) + embedding similarity (fallback).

PRIMARY: Keyword trigger
  Teacher says "Our topic is Mesolithic" or "Our next topic is Paleolithic"
  → Instant match, no ML needed, 98% accurate.

FALLBACK: Embedding similarity (numpy cosine)
  Used only when keyword trigger doesn't fire.

Keyword trigger patterns (Hindi + English + Hinglish):
  "our topic is X"
  "our next topic is X"
  "today's topic is X"
  "ab hum X padhenge"
  "ab hum X ki baat karenge"
  "hum X ke baare mein padhenge"
  "topic hai X"
  "X topic hai"
  "X ke baare mein"  (with topic name exactly)
  + any alias of X appearing verbatim in the above patterns
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from app.prep.embedder_v2 import embed_query, load_chapter_matrix, EMBEDDING_DIM
from app.live.beats import BeatTrigger, build_beat_index, match_beat, resolve_storyboard

# ── Tuning constants ──────────────────────────────────────────────────────────
SIMILARITY_THRESHOLD = 0.52
ALIAS_BOOST          = 0.06
MIN_WORDS            = 4

# ── Feature flag — set False to disable embedding fallback (keyword-only mode) ──
EMBEDDING_FALLBACK_ENABLED = False   # ← change to True to re-enable

# Keyword trigger patterns — X will be replaced with topic name / alias
# Using {kw} placeholder for the topic keyword
_TRIGGER_PATTERNS = [
    # English patterns
    r"our topic is\s+{kw}",
    r"our next topic is\s+{kw}",
    r"our next topic\s+{kw}",
    r"today.?s topic is\s+{kw}",
    r"topic is\s+{kw}",
    r"topic for today is\s+{kw}",
    r"we.?re going to (study|learn|cover|discuss|talk about)\s+{kw}",
    r"let.?s (study|learn|cover|discuss|talk about)\s+{kw}",
    r"(study|learn|cover|discuss|talk about)\s+{kw}",
    r"move (on )?to\s+{kw}",
    r"next (is|topic)\s+{kw}",
    r"{kw}\s+(topic|chapter|period|age|era)",
    r"(about|regarding)\s+{kw}",
    # Hindi / Hinglish patterns
    r"ab hum\s+{kw}",
    r"hum\s+{kw}\s+(padhenge|dekhenge|samjhenge|ki baat|ke baare)",
    r"{kw}\s+(padhenge|dekhenge|samjhenge|padenge|parhenge)",
    r"{kw}\s+ke baare mein",
    r"{kw}\s+ki baat",
    r"topic hai\s+{kw}",
    r"hamara topic\s+{kw}",
    r"aaj ka topic\s+{kw}",
    r"aaj hum\s+{kw}",
    r"shuru karte hain\s+{kw}",
    r"{kw}\s+shuru",
    r"chalte hain\s+{kw}",
    r"{kw}\s+start",
    # The same phrases in Devanagari — a Hindi speech-to-text model (hi-IN)
    # writes Hindi words, and often English ones too, in Devanagari.
    r"अब हम\s+{kw}",
    r"आज हम\s+{kw}",
    r"हम\s+{kw}\s+(पढ़ेंगे|देखेंगे|समझेंगे|की बात|के बारे)",
    r"{kw}\s+(पढ़ेंगे|देखेंगे|समझेंगे)",
    r"{kw}\s+के बारे में",
    r"{kw}\s+की बात",
    r"टॉपिक है\s+{kw}",
    r"(हमारा|आज का|अगला|नेक्स्ट)\s+टॉपिक\s+(है\s+)?{kw}",
    r"शुरू करते हैं\s+{kw}",
    r"{kw}\s+(शुरू|स्टार्ट)",
    r"चलते हैं\s+{kw}",
    r"{kw}\s+(टॉपिक|चैप्टर|काल|युग)",
]

# Noise/filler phrases — never trigger matching
_NOISE_PHRASES: frozenset[str] = frozenset({
    "", "um", "uh", "hmm", "hm", "ah", "oh", "okay", "ok", "yes", "no",
    "yeah", "yep", "right", "sure", "good", "so", "like", "well", "now",
    "haan", "nahi", "bas", "acha", "theek", "theek hai", "haan ji",
    "chalte hain", "dekho", "sunno", "samjho",
})


# ── Per-session state ─────────────────────────────────────────────────────────

@dataclass
class ChapterState:
    """Loaded once when teacher selects a chapter. Held in memory."""
    subject:      str
    chapter_name: str
    matrix:       np.ndarray          # (n_topics, 1024) float32
    metadata:     list[dict]          # [{topic_id, topic_slug, topic_text, order_index}, ...]
    aliases:      dict[str, list[str]] # {topic_id: [alias1, alias2, ...]}

    # Per-session matching state
    current_topic_id:  Optional[str] = None
    current_score:     float         = 0.0
    pending_topic_id:  Optional[str] = None
    pending_count:     int           = 0

    # Rolling transcript window — SHORT window = less carryover from previous topic
    transcript_chunks: list[str]     = field(default_factory=list)
    window_seconds:    int           = 10   # only last ~2 chunks (was 35 — too much carryover)

    # Board content for every topic, loaded once so nothing hits the DB mid-class:
    #   {topic_id: {"assets": [...], "summary": {...}, "storyboard": {...}|None}}
    # One compiled regex per topic (all trigger patterns x all its names), built at load.
    topic_patterns:  list[tuple[str, re.Pattern]] = field(default_factory=list)
    content:         dict[str, dict]              = field(default_factory=dict)
    beat_index:      dict[str, list[BeatTrigger]] = field(default_factory=dict)
    current_beat_id: Optional[str]                = None
    # Which elements of each beat have been revealed: {(topic_id, beat_id): {index, ...}}
    revealed:        dict[tuple[str, str], set[int]] = field(default_factory=dict)


@dataclass
class MatchResult:
    action:    str              # "show" | "keep" | "blank"
    topic_id:  Optional[str]
    topic_text: Optional[str]
    score:     float
    reason:    str              # for logging


# ── Keyword trigger (PRIMARY matcher) ────────────────────────────────────────

def keyword_match(text: str, state: 'ChapterState') -> Optional[str]:
    """
    PRIMARY matching method — scans transcript for trigger phrases.

    Returns topic_id if a keyword trigger fired, else None.

    How it works:
    1. For every topic in the chapter, try all its aliases as keywords
    2. Check if any _TRIGGER_PATTERN matches with that keyword in the text
    3. First match wins and returns that topic_id instantly

    Examples that will trigger:
      "our topic is Mesolithic"         → Mesolithic
      "our next topic is Paleolithic"   → Paleolithic
      "ab hum Indus script padhenge"    → Indus script
      "Mesolithic ke baare mein"        → Mesolithic
      "let's talk about Major sites"    → Major sites
      "aaj ka topic hai Neolithic age"  → Neolithi
    """
    found = find_topic_announcement(text, state)
    return found[0] if found else None


def find_topic_announcement(text: str, state: 'ChapterState') -> Optional[tuple[str, int]]:
    """
    Like keyword_match, but also says where the announcement ends:
    (topic_id, end offset in the normalised text), or None.
    """
    # NFC: the same Hindi letter can arrive as one code point or two (e.g. ढ़)
    text_lower = unicodedata.normalize("NFC", text).lower().strip()
    if not text_lower:
        return None

    if not state.topic_patterns:
        state.topic_patterns = build_topic_patterns(state.metadata, state.aliases)

    # The announcement spoken first wins (not the topic that comes first in the chapter).
    best = None
    for topic_id, pattern in state.topic_patterns:
        # The big pattern is slow; it cannot match unless one of the topic's names is there.
        names = _PATTERN_NAMES.get(pattern)
        if names is not None and not any(name in text_lower for name in names):
            continue
        m = pattern.search(text_lower)
        if m and (best is None or m.start() < best[1].start()):
            best = (topic_id, m)
    if best:
        print(f"[keyword] TRIGGER '{best[1].group(0)}' → topic {best[0]}")
        return best[0], best[1].end()

    return None


_PATTERN_NAMES: dict[re.Pattern, tuple[str, ...]] = {}   # announcement pattern → the names it looks for


def build_topic_patterns(
    metadata: list[dict],
    aliases: dict[str, list[str]],
) -> list[tuple[str, re.Pattern]]:
    """
    Compile, once per chapter, one regex per topic covering every trigger
    pattern with every name of the topic. Matching a transcript is then a
    handful of searches, cheap enough to run on every interim transcript.
    Topics keep chapter order, so the first topic that matches still wins.
    """
    compiled: list[tuple[str, re.Pattern]] = []
    for topic in metadata:
        names: list[str] = []
        topic_id = topic["topic_id"]
        keywords = [topic["topic_text"].lower()] + aliases.get(topic_id, [])
        parts = []
        for kw in dict.fromkeys(k.strip() for k in keywords):
            if len(kw) < 3:
                continue
            escaped = re.escape(kw)
            names.append(unicodedata.normalize("NFC", kw).lower())
            parts.extend(f"(?:{p.replace('{kw}', escaped)})" for p in _TRIGGER_PATTERNS)
        if parts:
            pattern = unicodedata.normalize("NFC", "|".join(parts))
            compiled.append((topic_id, re.compile(pattern, re.IGNORECASE)))
            _PATTERN_NAMES[compiled[-1][1]] = tuple(names)
    return compiled


# ── Chapter loader ────────────────────────────────────────────────────────────

async def load_chapter(subject: str, chapter_name: str) -> ChapterState:
    """
    Load chapter embeddings + metadata + aliases into memory.
    Called once when teacher selects chapter from dropdown.
    """
    from app.db.postgres import get_pool

    # Load numpy matrix from disk
    matrix, metadata = load_chapter_matrix(subject, chapter_name)

    # Load ALL aliases for this chapter in ONE query (batch — much faster)
    pool = get_pool()
    topic_ids = [m["topic_id"] for m in metadata]

    aliases: dict[str, list[str]] = {tid: [] for tid in topic_ids}
    if topic_ids:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT topic_id::text, alias_text FROM topic_aliases "
                "WHERE topic_id = ANY($1::uuid[])",
                topic_ids,
            )
        for row in rows:
            tid = row["topic_id"]
            if tid in aliases:
                aliases[tid].append(row["alias_text"].lower())

    # Board content (assets, summary, storyboard) for the whole chapter
    from app.db.postgres import get_chapter_live_content
    content = await get_chapter_live_content(topic_ids)
    beat_index: dict[str, list[BeatTrigger]] = {}
    for tid, item in content.items():
        item["storyboard"] = resolve_storyboard(item["storyboard"], item["assets"])
        beat_index[tid] = build_beat_index(item["storyboard"])

    print(
        f"[matcher_v2] Chapter loaded: '{chapter_name}' "
        f"— {len(metadata)} topics, matrix={matrix.shape}, "
        f"aliases={sum(len(v) for v in aliases.values())}, "
        f"storyboards={sum(1 for c in content.values() if c['storyboard'])}"
    )

    return ChapterState(
        subject=subject,
        chapter_name=chapter_name,
        matrix=matrix,
        metadata=metadata,
        aliases=aliases,
        topic_patterns=build_topic_patterns(metadata, aliases),
        content=content,
        beat_index=beat_index,
    )


# ── Storyboard beats ──────────────────────────────────────────────────────────

def first_beat_id(state: ChapterState, topic_id: Optional[str]) -> Optional[str]:
    """Opening beat of a topic's storyboard, or None if it has no storyboard."""
    board = state.content.get(topic_id or "", {}).get("storyboard")
    return board["beats"][0]["id"] if board and board.get("beats") else None


def advance_beat(state: ChapterState, chunk: str) -> Optional[str]:
    """
    Move to the beat the teacher just mentioned, within the topic on screen.
    Returns the new beat id only when it changes, else None.
    """
    beat_id = match_beat(state.beat_index.get(state.current_topic_id or "", []), chunk)
    if beat_id and beat_id != state.current_beat_id:
        state.current_beat_id = beat_id
        return beat_id
    return None


def force_beat(state: ChapterState, beat_id: str) -> bool:
    """Teacher tapped a beat. Keeps server state in step with the board."""
    board = state.content.get(state.current_topic_id or "", {}).get("storyboard")
    if board and any(b["id"] == beat_id for b in board["beats"]):
        state.current_beat_id = beat_id
        return True
    return False


# ── Rolling window builder ────────────────────────────────────────────────────

def add_transcript_chunk(state: ChapterState, chunk: str) -> str:
    """
    Add a new ASR chunk to the rolling buffer and return the current window text.
    Keeps approximately the last window_seconds of speech
    (assuming ~5s per chunk → keep last 7 chunks for 35s window).
    """
    chunks_to_keep = max(1, state.window_seconds // 5)
    state.transcript_chunks.append(chunk.strip())
    # Keep only last N chunks
    if len(state.transcript_chunks) > chunks_to_keep:
        state.transcript_chunks = state.transcript_chunks[-chunks_to_keep:]
    return " ".join(state.transcript_chunks)


# ── Core matching ─────────────────────────────────────────────────────────────

def switch_topic_by_keyword(state: ChapterState, text: str) -> Optional[MatchResult]:
    """
    If `text` announces a topic ("ab hum X padhenge"), switch to it at once
    (no debounce) and return the "show" result; otherwise return None.
    """
    return set_topic(state, keyword_match(text, state), "keyword_trigger")


def set_topic(state: ChapterState, topic_id: Optional[str], reason: str) -> Optional[MatchResult]:
    """Put a topic on the board, at its first beat. Returns the "show" result, or None if unknown."""
    topic = next((m for m in state.metadata if m["topic_id"] == topic_id), None)
    if not topic:
        return None

    state.current_topic_id = topic_id
    state.current_beat_id  = first_beat_id(state, topic_id)
    state.current_score    = 1.0
    state.pending_topic_id = None
    state.pending_count    = 0
    # Clear the window so old words don't carry over
    state.transcript_chunks = []
    return MatchResult("show", topic_id, topic["topic_text"], 1.0, reason)


def match_window(state: ChapterState, window_text: str) -> MatchResult:
    """
    Match the rolling transcript window against chapter topics.

    PRIMARY:  keyword_match  — "our topic is X", "ab hum X padhenge" etc.
    FALLBACK: embedding similarity — numpy cosine (used when keyword doesn't fire)

    Returns MatchResult with action:
      "show"  — switch display to this topic
      "keep"  — keep showing current topic
      "blank" — no match
    """
    cleaned = window_text.strip()

    # ── Pre-filter ────────────────────────────────────────────────────────────
    if cleaned.lower() in _NOISE_PHRASES:
        return MatchResult("blank", None, None, 0.0, "noise_phrase")

    words = cleaned.split()
    if len(words) < MIN_WORDS:
        return MatchResult("blank", None, None, 0.0, "too_short")

    if state.matrix.shape[0] == 0:
        return MatchResult("blank", None, None, 0.0, "empty_chapter")

    # ── PRIMARY: Keyword trigger ──────────────────────────────────────────────
    kw_result = switch_topic_by_keyword(state, cleaned)
    if kw_result:
        return kw_result

    # ── FALLBACK: Embedding similarity (disabled when EMBEDDING_FALLBACK_ENABLED=False) ──
    if not EMBEDDING_FALLBACK_ENABLED:
        # Keyword-only mode:
        # - If a topic is already showing → KEEP it (sticky until next keyword)
        # - If nothing showing yet → blank (wait for first keyword)
        if state.current_topic_id:
            curr_text = next(
                (m["topic_text"] for m in state.metadata
                 if m["topic_id"] == state.current_topic_id), ""
            )
            return MatchResult("keep", state.current_topic_id, curr_text,
                               state.current_score, "keyword_only_sticky")
        return MatchResult("blank", None, None, 0.0, "keyword_only_waiting")
    query_emb = embed_query(cleaned)
    scores    = state.matrix @ query_emb

    # Alias word-boundary boost
    window_lower = cleaned.lower()
    for i, topic in enumerate(state.metadata):
        for alias in state.aliases.get(topic["topic_id"], []):
            if alias and len(alias) > 3:
                if re.search(r'\b' + re.escape(alias) + r'\b', window_lower):
                    scores[i] = min(1.0, scores[i] + ALIAS_BOOST)
                    break

    best_idx   = int(np.argmax(scores))
    best_score = float(scores[best_idx])
    best_topic = state.metadata[best_idx]
    best_id    = best_topic["topic_id"]
    best_text  = best_topic["topic_text"]

    # Threshold gate
    if best_score < SIMILARITY_THRESHOLD:
        state.pending_topic_id = None
        state.pending_count    = 0
        return MatchResult("blank", None, None, best_score, f"below_threshold({best_score:.3f})")

    # Already showing this topic → keep
    if best_id == state.current_topic_id:
        state.current_score    = best_score
        state.pending_topic_id = None
        state.pending_count    = 0
        return MatchResult("keep", best_id, best_text, best_score, "same_topic")

    # Debounce for embedding-based switch (still needs 2 consecutive)
    if best_id == state.pending_topic_id:
        state.pending_count += 1
    else:
        state.pending_topic_id = best_id
        state.pending_count    = 1

    if state.pending_count >= 2:
        state.current_topic_id = best_id
        state.current_beat_id  = first_beat_id(state, best_id)
        state.current_score    = best_score
        state.pending_topic_id = None
        state.pending_count    = 0
        return MatchResult("show", best_id, best_text, best_score, f"embedding({best_score:.3f})")

    # Not enough consecutive windows
    if state.current_topic_id:
        curr_text = next(
            (m["topic_text"] for m in state.metadata if m["topic_id"] == state.current_topic_id), ""
        )
        return MatchResult("keep", state.current_topic_id, curr_text,
                           state.current_score, f"debounce({state.pending_count}/2)")

    return MatchResult("blank", None, None, best_score, f"debounce_no_current({state.pending_count}/2)")


def force_topic(state: ChapterState, topic_id: str) -> MatchResult:
    """
    Teacher manually selects a topic from the panel.
    Immediately switch and reset debounce.
    """
    topic = next((m for m in state.metadata if m["topic_id"] == topic_id), None)
    if not topic:
        return MatchResult("blank", None, None, 0.0, "topic_not_found")

    state.current_topic_id = topic_id
    state.current_beat_id  = first_beat_id(state, topic_id)
    state.current_score    = 1.0
    state.pending_topic_id = None
    state.pending_count    = 0
    return MatchResult("show", topic_id, topic["topic_text"], 1.0, "teacher_override")


def reset_state(state: ChapterState) -> None:
    """Reset matching state for a new lecture session (same chapter)."""
    state.current_topic_id  = None
    state.current_beat_id   = None
    state.revealed          = {}
    state.current_score     = 0.0
    state.pending_topic_id  = None
    state.pending_count     = 0
    state.transcript_chunks = []
