"""
app/prep/llm_processor.py
──────────────────────────
LLM Concept Breakdown + Subject Tagging (Section 5.2).

Uses Gemini 2.5 Flash for concept extraction — replaces MiniMax-M3.
Gemini returns clean JSON reliably; the MiniMax workarounds
(_strip_think_tags, _parse_possibly_concatenated_json, _dict_to_str)
are kept as defensive helpers in case of any model quirks.
"""

import json
import re
from app.llm_client import gemini_model, GEMINI_MODEL


# ── Defensive helpers (kept for robustness) ───────────────────────────────────

def _strip_think_tags(text: str) -> str:
    """Strip <think>...</think> chain-of-thought blocks and markdown fences."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"```(?:json)?", "", text)
    return text.strip()


def _parse_possibly_concatenated_json(text: str):
    """
    Parse JSON that may be:
      A) a proper array:          [ {...}, {...} ]
      B) an object wrapping array: { "concepts": [ {...} ] }
      C) concatenated objects:     {...}\n{...}\n{...}
    """
    text = text.strip()
    if not text:
        return []
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        if "Extra data" not in str(exc):
            raise
        decoder, objects, idx = json.JSONDecoder(), [], 0
        while idx < len(text):
            while idx < len(text) and text[idx] in " \t\n\r":
                idx += 1
            if idx >= len(text):
                break
            try:
                obj, end_idx = decoder.raw_decode(text, idx)
                objects.append(obj)
                idx = end_idx
            except json.JSONDecodeError:
                break
        return objects if objects else []


def _dict_to_str(d: dict) -> str:
    """Flatten a dict returned where a plain string was expected."""
    for key in ("content", "text", "description", "summary", "value", "fact"):
        if key in d and isinstance(d[key], str) and d[key].strip():
            return d[key].strip()
    for v in d.values():
        if isinstance(v, str) and v.strip():
            return v.strip()
    return json.dumps(d)


# ── System prompt ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are a teaching-content analyst. Given raw lecture text and
the subject name, break it into distinct teachable concepts.

For each concept, return a JSON object with these exact fields:
- "title": short concept name (max 8 words)
- "subject": the subject name passed to you (unchanged)
- "summary": 2-3 sentence explanation suitable for a student
- "trigger_phrases": array of 5-8 example sentences a teacher might say when
  reaching this concept (include natural Hindi-English code-switched phrasing
  e.g. "toh yahan Battle of Plassey hui thi, 1757 mein")
- "relatable_example": a simple real-life analogy a student would relate to
- "interesting_fact": one surprising fact not commonly in textbooks
- "visual_type": one or more of ["map", "timeline", "image", "person", "diagram"]
- "visual_query": a short search-friendly phrase (5-8 words) for content APIs

Return ONLY a valid JSON array of these objects. No markdown, no extra text."""


# ── Main extraction ───────────────────────────────────────────────────────────

def extract_concepts(raw_text: str, subject: str) -> list[dict]:
    """
    Break raw lecture text into structured teachable concepts via Gemini 2.5 Flash.
    """
    from google.genai import types as gtypes

    user_message = f"Subject: {subject}\n\n{raw_text}"
    full_prompt  = f"{SYSTEM_PROMPT}\n\n{user_message}"

    cfg  = gtypes.GenerateContentConfig(temperature=0.3)
    resp = gemini_model.generate_content(full_prompt, config=cfg)

    raw_json = (resp.text or "").strip()
    raw_json = _strip_think_tags(raw_json)
    parsed   = _parse_possibly_concatenated_json(raw_json)

    if isinstance(parsed, list):
        concepts = parsed
    elif isinstance(parsed, dict):
        concepts = next((v for v in parsed.values() if isinstance(v, list)), [parsed])
    else:
        concepts = []

    # ── Normalise every concept dict ──────────────────────────────────────────
    STRING_FIELDS = ("title", "subject", "summary",
                     "relatable_example", "interesting_fact", "visual_query")
    for concept in concepts:
        vt = concept.get("visual_type", [])
        if isinstance(vt, str):
            concept["visual_type"] = [vt]
        elif not isinstance(vt, list):
            concept["visual_type"] = []

        for field in STRING_FIELDS:
            val = concept.get(field, "")
            if isinstance(val, dict):
                concept[field] = _dict_to_str(val)
            elif not isinstance(val, str):
                concept[field] = str(val) if val else ""

        tp = concept.get("trigger_phrases", [])
        if isinstance(tp, str):
            concept["trigger_phrases"] = [tp]
        elif isinstance(tp, list):
            concept["trigger_phrases"] = [
                _dict_to_str(p) if isinstance(p, dict) else str(p) for p in tp
            ]
        else:
            concept["trigger_phrases"] = []

        concept.setdefault("subject", subject)
        if not concept["subject"]:
            concept["subject"] = subject

    return concepts


def extract_concepts_from_slides(slides: list[dict], subject: str) -> list[dict]:
    """Run extract_concepts over all slides, chunking if > 3000 words."""
    CHUNK_WORDS = 3000
    full_text = "\n\n".join(
        f"[Slide {s['slide_number']}]\n{s['text']}\n{s['notes']}"
        for s in slides if s["text"] or s["notes"]
    )
    words = full_text.split()
    if len(words) <= CHUNK_WORDS:
        return extract_concepts(full_text, subject)

    all_concepts: list[dict] = []
    for i in range(0, len(words), CHUNK_WORDS):
        chunk = " ".join(words[i: i + CHUNK_WORDS])
        all_concepts.extend(extract_concepts(chunk, subject))
    return all_concepts
