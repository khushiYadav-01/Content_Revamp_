"""
app/prep/storyboard.py
───────────────────────
Stage 3c: Storyboard builder.

For each topic, Gemini plans 4-6 "beats" that together explain the topic — a
mix of key facts, a timeline, a map, a comparison table, a flow and the best
approved images. Structured beats are stored as data and drawn by the frontend,
so they are always sharp and need no download in class.

Stored in topics.storyboard (JSONB):

    {
      "version": 1,
      "beats": [
        {"id": "b1", "type": "map", "title": "...", "caption": "...",
         "triggers": ["harappa", "हड़प्पा"], "data": {...}},
        ...
      ]
    }

Beat types and their data:
    key_facts  {"points": [str]}
    timeline   {"events": [{"label": str, "title": str, "detail": str}]}
    map        {"places": [{"name": str, "lat": float, "lng": float, "note": str}]}
    compare    {"columns": [str], "rows": [[str]]}
    flow       {"steps": [{"title": str, "detail": str}]}
    image      {"asset_id": str}          (URL is resolved at class start)

Every beat also has "parts": for each element (place, event, row, step, fact) the
words that reveal it. In class an element appears when the teacher says one of
its words, so the board builds up as the explanation goes on.

Run after visual_builder + review, so approved images can be placed in beats:
    python -m scripts.build_storyboard --subject History --chapter "..."
"""

from __future__ import annotations

import json
import re

from app.db.postgres import get_pool
from app.live.beats import ensure_parts

STORYBOARD_VERSION = 2      # 2: beats carry `parts` (per-element reveal keys)
BEAT_TYPES   = ("key_facts", "timeline", "map", "compare", "flow", "image")
MAX_BEATS    = 7
MAX_PER_TYPE = 2      # variety: never more than two beats of the same kind
MAX_TRIGGERS = 8


# ── Normalisation (pure — Gemini output is never trusted as-is) ───────────────

def _list(value) -> list:
    """Model output is untrusted: a field that should be a list may be null, a number or a string."""
    return value if isinstance(value, list) else []


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


# Each cleaner returns (data, kept): the tidy data, and for every element it kept,
# that element's position in the original list — so the per-element keys the
# model wrote ("parts") stay lined up after bad elements are dropped.

def _clean_key_facts(data: dict):
    kept = [(i, _text(p, 180)) for i, p in enumerate(_list(data.get("points"))) if _text(p, 180)][:5]
    if len(kept) < 2:
        return None
    return {"points": [p for _, p in kept]}, [i for i, _ in kept]


def _clean_timeline(data: dict):
    kept = []
    for i, e in enumerate(_list(data.get("events"))):
        if not isinstance(e, dict):
            continue
        label, title = _text(e.get("label"), 30), _text(e.get("title"), 80)
        if label and title:
            kept.append((i, {"label": label, "title": title, "detail": _text(e.get("detail"), 160)}))
    kept = kept[:7]
    if len(kept) < 2:
        return None
    return {"events": [e for _, e in kept]}, [i for i, _ in kept]


def _clean_map(data: dict):
    kept = []
    for i, p in enumerate(_list(data.get("places"))):
        if not isinstance(p, dict):
            continue
        try:
            lat, lng = float(p.get("lat")), float(p.get("lng"))
        except (TypeError, ValueError):
            continue
        name = _text(p.get("name"), 60)
        in_range = -90 <= lat <= 90 and -180 <= lng <= 180
        if name and in_range and not (lat == 0 and lng == 0):
            kept.append((i, {"name": name, "lat": lat, "lng": lng, "note": _text(p.get("note"), 120)}))
    kept = kept[:10]
    if not kept:
        return None
    return {"places": [p for _, p in kept]}, [i for i, _ in kept]


def _clean_compare(data: dict):
    columns = [_text(c, 40) for c in _list(data.get("columns")) if _text(c, 40)]
    if not 2 <= len(columns) <= 4:
        return None
    kept = [
        (i, [_text(cell, 120) for cell in row])
        for i, row in enumerate(_list(data.get("rows")))
        if isinstance(row, list) and len(row) == len(columns)
    ][:6]
    if len(kept) < 2:
        return None
    return {"columns": columns, "rows": [r for _, r in kept]}, [i for i, _ in kept]


def _clean_flow(data: dict):
    kept = []
    for i, st in enumerate(data.get("steps", [])):
        if isinstance(st, dict) and _text(st.get("title"), 60):
            kept.append((i, {"title": _text(st.get("title"), 60), "detail": _text(st.get("detail"), 140)}))
    kept = kept[:6]
    if len(kept) < 2:
        return None
    return {"steps": [x for _, x in kept]}, [i for i, _ in kept]


_CLEANERS = {
    "key_facts": _clean_key_facts,
    "timeline":  _clean_timeline,
    "map":       _clean_map,
    "compare":   _clean_compare,
    "flow":      _clean_flow,
}


def normalize_storyboard(raw, valid_asset_ids: set[str]) -> dict | None:
    """
    Validate and tidy a storyboard produced by Gemini.

    Drops malformed beats, image beats that point at unknown or repeated assets,
    and beats beyond the variety limits. A trigger claimed by an earlier beat is
    removed from later ones so one spoken word can never mean two beats.
    Returns None when nothing usable is left.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("beats"), list):
        return None

    beats: list[dict] = []
    per_type: dict[str, int] = {}
    used_assets: set[str] = set()
    used_triggers: set[str] = set()

    for item in raw["beats"]:
        if len(beats) >= MAX_BEATS:
            break
        if not isinstance(item, dict):
            continue
        btype = str(item.get("type", "")).strip().lower()
        if btype not in BEAT_TYPES or per_type.get(btype, 0) >= MAX_PER_TYPE:
            continue
        data = item.get("data") if isinstance(item.get("data"), dict) else {}

        if btype == "image":
            asset_id = str(data.get("asset_id", "")).strip()
            if asset_id not in valid_asset_ids or asset_id in used_assets:
                continue
            used_assets.add(asset_id)
            clean, parts = {"asset_id": asset_id}, []
        else:
            cleaned = _CLEANERS[btype](data)
            if cleaned is None:
                continue
            clean, kept = cleaned
            raw_parts = item.get("parts") if isinstance(item.get("parts"), list) else []
            parts = [raw_parts[i] if i < len(raw_parts) else [] for i in kept]

        triggers: list[str] = []
        for t in item.get("triggers", []) if isinstance(item.get("triggers"), list) else []:
            t = _text(t, 40).lower()
            if len(t) >= 3 and t not in used_triggers:
                used_triggers.add(t)
                triggers.append(t)
            if len(triggers) >= MAX_TRIGGERS:
                break

        per_type[btype] = per_type.get(btype, 0) + 1
        beats.append({
            "id":       f"b{len(beats) + 1}",
            "type":     btype,
            "title":    _text(item.get("title"), 70),
            "caption":  _text(item.get("caption"), 160),
            "triggers": triggers,
            "data":     clean,
            "parts":    parts,
        })

    if not beats:
        return None
    # Tidy the per-element keys and add the obvious ones (a place's name, an event's year…)
    return ensure_parts({"version": STORYBOARD_VERSION, "beats": beats})


def fallback_storyboard(key_points: list[str], assets: list[dict]) -> dict | None:
    """
    Storyboard without Gemini: the existing key points plus the best images.
    These beats have no triggers; the teacher steps through them by tap or clicker.
    """
    beats = []
    if key_points:
        beats.append({"type": "key_facts", "title": "Key points", "data": {"points": key_points}})
    for asset in assets[:3]:
        beats.append({
            "type":    "image",
            "title":   (asset.get("display_config") or {}).get("title", ""),
            "data":    {"asset_id": str(asset["id"])},
        })
    return normalize_storyboard({"beats": beats}, {str(a["id"]) for a in assets})


# ── Gemini ────────────────────────────────────────────────────────────────────

_PROMPT = """You are planning the smart-board visuals for one topic of an Indian government exam class (UPSC/SSC/State PSC).
The teacher explains the topic aloud in Hindi, English and Hinglish. The board must make the explanation easier to follow.

Subject: "{subject}"
Chapter: "{chapter}"
Topic: "{topic}"
Existing notes for this topic: {notes}

Approved images you may place on the board (use the id exactly; do not invent ids):
{assets}

Plan a storyboard of 4 to 6 beats, in the order a teacher would naturally teach the topic.
Each beat shows ONE thing. Use a mix of beat types — never more than two beats of the same type —
and pick only types that genuinely fit this topic.

Beat types and the "data" each needs:
- "key_facts": {{"points": [3-5 short exam-relevant facts]}}
- "timeline":  {{"events": [{{"label": "year or period", "title": "what happened", "detail": "one line"}}]}}  (3-6 events, chronological)
- "map":       {{"places": [{{"name": "...", "lat": 0.0, "lng": 0.0, "note": "why it matters"}}]}}  (real coordinates of real places only)
- "compare":   {{"columns": ["Aspect", "A", "B"], "rows": [["...", "...", "..."]]}}  (2-4 columns, 3-5 rows)
- "flow":      {{"steps": [{{"title": "...", "detail": "one line"}}]}}  (cause to effect, or a process, 3-5 steps)
- "image":     {{"asset_id": "<id from the list above>"}}  (only if a listed image clearly fits)

Every beat also needs:
- "title": at most 6 words
- "caption": one sentence saying what the students should notice
- "parts": one list per element of "data", in the same order (one per fact, event, place, row or step;
  omit for "image"). Each list has 2-5 words the teacher would SAY when talking about THAT element —
  its name, year, or its key term — in English/Hinglish spelling and in Devanagari.
  Example for places Harappa, Lothal: [["harappa", "हड़प्पा", "ravi"], ["lothal", "लोथल", "dockyard"]]
- "triggers": 4-8 words or short phrases the teacher would SAY while on this beat and not on the others.
  Use names, places, years and terms specific to this beat. Give each important term in English/Hinglish
  spelling AND in Devanagari (for example "harappa" and "हड़प्पा"), because the speech-to-text may write either.
  Do not use generic words (like "history", "important", "next") or the topic name itself.

Rules:
- Facts must be accurate and standard for this exam. If unsure of a fact, date or coordinate, leave it out.
- Text on the board is simple English. Keep every line short enough to read from the back of a classroom.

Return ONLY JSON of the form {{"beats": [{{"type": "...", "title": "...", "caption": "...", "triggers": [...], "parts": [[...]], "data": {{...}}}}]}}"""


def _parse_json(raw: str) -> dict:
    raw = re.sub(r"^```(?:json)?\s*", "", raw.strip())
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


def generate_storyboard(
    topic_text: str,
    chapter_name: str,
    subject_name: str,
    key_points: list[str],
    summary: str,
    assets: list[dict],
) -> dict | None:
    """Ask Gemini for a storyboard and normalise it. Returns None if both attempts fail."""
    from google.genai import types as gtypes
    from app.llm_client import gemini_model

    asset_lines = [
        f'- id: {a["id"]} | {(a.get("display_config") or {}).get("title", "")} '
        f'| {(a.get("display_config") or {}).get("reason", "")}'
        for a in assets
    ]
    notes = json.dumps({"summary": summary, "key_points": key_points}, ensure_ascii=False)
    prompt = _PROMPT.format(
        subject=subject_name,
        chapter=chapter_name,
        topic=topic_text,
        notes=notes,
        assets="\n".join(asset_lines) or "(none)",
    )
    config = gtypes.GenerateContentConfig(temperature=0.3, response_mime_type="application/json")
    valid_ids = {str(a["id"]) for a in assets}

    for attempt in (1, 2):
        try:
            resp = gemini_model.generate_content(prompt, config=config)
            board = normalize_storyboard(_parse_json(resp.text or ""), valid_ids)
            if board and len(board["beats"]) >= 2:
                return board
            print(f"    [storyboard] attempt {attempt}: fewer than 2 usable beats")
        except (json.JSONDecodeError, ValueError) as e:
            print(f"    [storyboard] attempt {attempt}: bad JSON ({e})")
    return None


# ── DB ────────────────────────────────────────────────────────────────────────

def _as_json(value, default):
    """asyncpg returns JSONB as text unless a codec is registered."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


async def _ensure_storyboard_column() -> None:
    async with get_pool().acquire() as conn:
        await conn.execute("ALTER TABLE topics ADD COLUMN IF NOT EXISTS storyboard JSONB")


async def _load_chapter_topics(subject: str, chapter_name: str) -> list[dict]:
    """Topics of a chapter with their notes, current storyboard and approved assets."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT t.id::text AS id, t.topic_text, to_jsonb(t) AS row
            FROM topics t
            JOIN chapters c ON c.id = t.chapter_id
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1 AND c.name = $2
            ORDER BY t.order_index
            """,
            subject, chapter_name,
        )
        asset_rows = await conn.fetch(
            """
            SELECT id::text AS id, topic_id::text AS topic_id, asset_type, display_config
            FROM assets
            WHERE topic_id = ANY($1::uuid[]) AND status = 'approved'
            ORDER BY score DESC NULLS LAST, order_index
            """,
            [r["id"] for r in rows],
        )

    assets_by_topic: dict[str, list[dict]] = {}
    for a in asset_rows:
        asset = dict(a)
        asset["display_config"] = _as_json(asset["display_config"], {})
        assets_by_topic.setdefault(asset["topic_id"], []).append(asset)

    topics = []
    for r in rows:
        row = _as_json(r["row"], {})
        topics.append({
            "id":         r["id"],
            "topic_text": r["topic_text"],
            "summary":    row.get("summary") or "",
            "key_points": _as_json(row.get("key_points"), []),
            "storyboard": _as_json(row.get("storyboard"), None),
            "assets":     assets_by_topic.get(r["id"], []),
        })
    return topics


async def run_storyboard_builder(subject: str, chapter_name: str, overwrite: bool = False) -> dict:
    """Build and save a storyboard for every topic of a chapter."""
    print("=" * 60)
    print(f"[storyboard] {subject} / {chapter_name}")
    print("=" * 60)

    await _ensure_storyboard_column()
    topics = await _load_chapter_topics(subject, chapter_name)
    if not topics:
        raise ValueError(f"No topics found for '{subject}' / '{chapter_name}'. Run sheet_sync first.")

    stats = {"total": len(topics), "built": 0, "fallback": 0, "skipped": 0, "failed": 0}

    for i, topic in enumerate(topics, 1):
        print(f"\n  [{i}/{len(topics)}] '{topic['topic_text'][:55]}' — {len(topic['assets'])} approved images")
        if topic["storyboard"] and not overwrite:
            print("    SKIP — already has a storyboard (use --overwrite to rebuild)")
            stats["skipped"] += 1
            continue

        board = None
        try:
            board = generate_storyboard(
                topic_text=topic["topic_text"],
                chapter_name=chapter_name,
                subject_name=subject,
                key_points=topic["key_points"],
                summary=topic["summary"],
                assets=topic["assets"],
            )
        except Exception as e:
            print(f"    ✗ Gemini error: {e}")

        if board is None:
            board = fallback_storyboard(topic["key_points"], topic["assets"])
            if board is None:
                print("    ✗ No storyboard (no notes and no approved images to fall back on)")
                stats["failed"] += 1
                continue
            stats["fallback"] += 1
            print("    ! Using fallback storyboard (key points + images, no triggers)")
        else:
            stats["built"] += 1

        async with get_pool().acquire() as conn:
            await conn.execute(
                "UPDATE topics SET storyboard = $1::jsonb WHERE id = $2::uuid",
                json.dumps(board, ensure_ascii=False), topic["id"],
            )
        print("    ✓ " + " → ".join(b["type"] for b in board["beats"]))

    return stats


async def get_storyboard_summary(subject: str, chapter_name: str) -> list[dict]:
    """Per-topic storyboard status for the --status flag."""
    await _ensure_storyboard_column()
    return [
        {
            "topic_text": t["topic_text"],
            "beats":      [b["type"] for b in (t["storyboard"] or {}).get("beats", [])],
            "triggers":   sum(len(b["triggers"]) for b in (t["storyboard"] or {}).get("beats", [])),
            "assets":     len(t["assets"]),
        }
        for t in await _load_chapter_topics(subject, chapter_name)
    ]
