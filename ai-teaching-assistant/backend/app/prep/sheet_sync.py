"""
app/prep/sheet_sync.py
───────────────────────
Stage 1: Sheet Sync — builds Subject > Chapter > Topic hierarchy in Postgres.

Two sheets are read:
  1. Topic List Sheet  — Sr.No | Subject | Topic Name | Details of the Topic | Unit
     Tab per subject: "History", "Polity", "Geography"
     • Topic Name   = chapter name
     • Details of the Topic = comma-separated actual topics

  2. Master Sheet — Subject | PPT link (via sub-sheets or direct)
     Used to attach ppt_url to each chapter.

Flow:
  read_topic_list_sheet()  → parse rows → upsert subjects/chapters/topics
  read_master_sheet_ppturls() → get {(subject, chapter_name): ppt_url}
  patch_chapter_ppt_urls() → update chapters table with ppt_url

Usage:
  from app.prep.sheet_sync import run_sheet_sync
  await run_sheet_sync(subject="History")   # one subject
  await run_sheet_sync()                    # all subjects in sheet
"""

from __future__ import annotations

import os
import re
import asyncio
from typing import Optional

from google.oauth2 import service_account
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv()

from app.db.postgres import (
    connect_db, close_db,
    upsert_subject, upsert_chapter, upsert_topic,
)

# ── Auth ──────────────────────────────────────────────────────────────────────
_SCOPES   = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
_KEY_PATH = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_PATH", "credentials/service-account-key.json")

# ── Sheet IDs ─────────────────────────────────────────────────────────────────
TOPIC_LIST_SHEET_ID = os.getenv("TOPIC_LIST_SHEET_ID", "")
MASTER_SHEET_ID     = os.getenv("MASTER_SHEET_ID", "")

# ── Topic list sheet columns (0-indexed) ──────────────────────────────────────
COL_SR_NO   = 0   # A — Sr. No.
COL_SUBJECT = 1   # B — Subject
COL_CHAPTER = 2   # C — Topic Name  (= chapter)
COL_DETAILS = 3   # D — Details of the Topic  (comma-separated actual topics)
COL_UNIT    = 6   # G — Unit  (may be absent in some tabs)

# ── MIME types ────────────────────────────────────────────────────────────────
_MIME_SLIDES = "application/vnd.google-apps.punch"


# ── Google Sheets service ─────────────────────────────────────────────────────

def _build_service():
    creds = service_account.Credentials.from_service_account_file(
        _KEY_PATH, scopes=_SCOPES,
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _get_rows(service, spreadsheet_id: str, tab: str, max_row: int = 500) -> list[list[str]]:
    """Fetch a tab as a list of plain-text rows."""
    result = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f"'{tab}'!A1:Z{max_row}",
        valueRenderOption="FORMATTED_VALUE",
    ).execute()
    return result.get("values", [])


def _get_tabs(service, spreadsheet_id: str) -> list[str]:
    """Return all tab names in a spreadsheet."""
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    return [s["properties"]["title"] for s in meta["sheets"]]


# ── Slug generation ───────────────────────────────────────────────────────────

def _make_slug(subject: str, chapter: str, topic_text: str) -> str:
    """
    Generate a stable topic_slug.
    e.g. "History", "Gandhian Era First Phase", "Champaran Satyagraha"
      → "hist_gandhian_era_first_phase_champaran_satyagraha"

    Rules:
    - Lowercase
    - Remove special chars, keep alphanumeric + spaces
    - Replace spaces with underscores
    - Max 80 chars
    """
    def clean(s: str) -> str:
        s = s.lower().strip()
        s = re.sub(r"[^a-z0-9\s]", "", s)
        s = re.sub(r"\s+", "_", s)
        return s

    subj_prefix = clean(subject)[:6]   # e.g. "histor" → "histor"
    topic_part  = clean(topic_text)[:70]
    return f"{subj_prefix}_{topic_part}"


# ── Topic List Sheet reader ───────────────────────────────────────────────────

def _parse_topic_details(details_raw: str) -> list[str]:
    """
    Split "Details of the Topic" cell into individual topic strings.

    Rules:
    - Split on comma
    - Strip whitespace
    - Skip empty strings
    - Skip items that look like page numbers or artifacts (pure digits < 5 chars)
    """
    parts = [p.strip() for p in details_raw.split(",")]
    topics = []
    for p in parts:
        if not p:
            continue
        # Skip pure numbers (page counts etc.)
        if re.match(r"^\d{1,4}$", p):
            continue
        topics.append(p)
    return topics


def read_topic_list_sheet(
    subject_filter: Optional[str] = None,
) -> dict[str, list[dict]]:
    """
    Read the Topic List Sheet and return structured data.

    Parameters
    ----------
    subject_filter : if given, only read that subject's tab (e.g. "History").
                     If None, read all tabs.

    Returns
    -------
    {
      "History": [
        {
          "sr_no": "1",
          "subject": "History",
          "chapter_name": "Prehistoric Age,Indus Valley Civilization",
          "unit": "UNIT 1",
          "topics": ["Palaeolithic", "Mesolithic", "Neolithic", ...]
        },
        ...
      ],
      "Polity": [...],
      ...
    }
    """
    service = _build_service()
    all_tabs = _get_tabs(service, TOPIC_LIST_SHEET_ID)

    # Subject tabs we care about (all caps variations handled)
    known_subjects = {"History", "Polity", "Geography", "GS/GA", "Maths", "Reasoning"}

    # Detect sheet structure:
    # Case A: Subject-wise tabs (tab name = subject e.g. "History", "Polity")
    # Case B: Single sheet with Subject column (all data in Sheet1 / one tab)
    subject_tabs = [t for t in all_tabs if t.strip() in known_subjects]
    single_sheet = len(subject_tabs) == 0   # no subject-named tabs found

    if single_sheet:
        # All data is in one sheet — filter by Subject column
        tabs_to_read = all_tabs[:1]   # read first (only) tab
    elif subject_filter:
        tabs_to_read = [
            t for t in all_tabs
            if t.strip().lower() == subject_filter.strip().lower()
        ]
        if not tabs_to_read:
            raise ValueError(
                f"Tab '{subject_filter}' not found in Topic List Sheet. "
                f"Available tabs: {all_tabs}"
            )
    else:
        tabs_to_read = subject_tabs

    result: dict[str, list[dict]] = {}

    for tab in tabs_to_read:
        print(f"\n[sheet_sync] Reading tab: '{tab}' (single_sheet={single_sheet})")
        rows = _get_rows(service, TOPIC_LIST_SHEET_ID, tab)

        if not rows:
            print(f"  [sheet_sync] Empty tab — skipping")
            continue

        # Skip header row (row 0)
        chapter_rows = []
        for row_idx, row in enumerate(rows[1:], start=2):
            # Pad row to at least COL_DETAILS + 1 columns
            while len(row) <= COL_DETAILS:
                row.append("")

            sr_no        = row[COL_SR_NO].strip()   if len(row) > COL_SR_NO   else ""
            subject_cell = row[COL_SUBJECT].strip()  if len(row) > COL_SUBJECT else ""
            chapter_name = row[COL_CHAPTER].strip()  if len(row) > COL_CHAPTER else ""
            details_raw  = row[COL_DETAILS].strip()  if len(row) > COL_DETAILS else ""
            unit         = row[COL_UNIT].strip()     if len(row) > COL_UNIT    else ""

            # Skip empty rows
            if not chapter_name and not details_raw:
                continue

            # Use subject cell value; in single_sheet mode filter by subject_filter
            subject_name = subject_cell or tab
            if single_sheet and subject_filter:
                if subject_name.strip().lower() != subject_filter.strip().lower():
                    continue   # skip rows belonging to other subjects

            if not details_raw:
                print(f"  [sheet_sync] Row {row_idx}: '{chapter_name}' — no details, skipping")
                continue

            topics = _parse_topic_details(details_raw)
            if not topics:
                print(f"  [sheet_sync] Row {row_idx}: '{chapter_name}' — no valid topics after parse")
                continue

            chapter_rows.append({
                "sr_no":        sr_no,
                "subject":      subject_name,
                "chapter_name": chapter_name,
                "unit":         unit,
                "topics":       topics,
            })
            print(f"  [sheet_sync] Row {row_idx}: '{chapter_name[:50]}' — {len(topics)} topics")

        # Group by subject name for result dict
        tab_key = subject_filter or tab
        result[tab_key] = chapter_rows
        print(f"[sheet_sync] '{tab_key}': {len(chapter_rows)} chapters read")

    return result


# ── Master Sheet PPT URL reader ───────────────────────────────────────────────

def _chip_uris_from_cell(cell_data: dict) -> list[str]:
    """Extract all URIs from chipRuns in a cell (raw API response)."""
    uris = []
    for run in cell_data.get("chipRuns", []):
        props = run.get("chip", {}).get("richLinkProperties", {})
        uri   = props.get("uri", "").strip()
        if uri:
            uris.append(uri)
    # Fallback: hyperlink field
    hl = cell_data.get("hyperlink", "").strip()
    if hl and hl not in uris:
        uris.append(hl)
    return uris


def _get_grid_raw(service, spreadsheet_id: str, range_str: str) -> list[list[dict]]:
    """Fetch raw cell data including chipRuns."""
    resp = service.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        ranges=[range_str],
        includeGridData=True,
        fields=(
            "sheets.data.rowData.values("
            "formattedValue,hyperlink,"
            "chipRuns.chip.richLinkProperties"
            ")"
        ),
    ).execute()
    return [
        row.get("values", [])
        for row in resp["sheets"][0]["data"][0].get("rowData", [])
    ]


def read_master_sheet_ppt_urls() -> dict[str, dict[str, str]]:
    """
    Walk the Master Sheet → sub-sheets and collect PPT URLs.

    Returns:
    {
      "History": {
        "Gandhian Era First Phase": "https://docs.google.com/presentation/d/...",
        ...
      },
      ...
    }

    Uses the existing app/sheets/reader.py logic but returns a clean dict
    keyed by (subject, chapter_name) for easy lookup.
    """
    # Import the existing reader which already handles all the chip/link logic
    from app.sheets.reader import read_all_chapters

    print("\n[sheet_sync] Reading Master Sheet for PPT URLs...")
    rows = read_all_chapters(MASTER_SHEET_ID)

    # Build lookup: subject → {chapter_name_lower → ppt_url}
    ppt_map: dict[str, dict[str, str]] = {}
    for row in rows:
        subj = row.subject.strip()
        chap = row.chapter.strip()
        url  = row.ppt_url.strip()
        if not url:
            continue
        if subj not in ppt_map:
            ppt_map[subj] = {}
        ppt_map[subj][chap.lower()] = url

    total = sum(len(v) for v in ppt_map.values())
    print(f"[sheet_sync] Found {total} PPT URLs across {len(ppt_map)} subjects")
    return ppt_map


# ── PPT URL matching ──────────────────────────────────────────────────────────

def _find_ppt_url(
    ppt_map: dict[str, dict[str, str]],
    subject: str,
    chapter_name: str,
) -> Optional[str]:
    """
    Find the best PPT URL match for a given subject + chapter name.

    Tries:
    1. Exact match (case-insensitive)
    2. Chapter name is a substring of master sheet chapter
    3. Master sheet chapter is a substring of our chapter name
    """
    subj_map = ppt_map.get(subject, {})
    if not subj_map:
        # Try case-insensitive subject lookup
        for k, v in ppt_map.items():
            if k.lower() == subject.lower():
                subj_map = v
                break

    if not subj_map:
        return None

    chapter_lower = chapter_name.lower()

    # 1. Exact
    if chapter_lower in subj_map:
        return subj_map[chapter_lower]

    # 2. Substring match
    for master_chap, url in subj_map.items():
        if chapter_lower in master_chap or master_chap in chapter_lower:
            return url

    # 3. Word overlap match (≥ 50% words match)
    our_words    = set(re.sub(r"[^a-z0-9\s]", "", chapter_lower).split())
    best_url     = None
    best_overlap = 0.0

    for master_chap, url in subj_map.items():
        master_words = set(re.sub(r"[^a-z0-9\s]", "", master_chap).split())
        if not our_words or not master_words:
            continue
        overlap = len(our_words & master_words) / max(len(our_words), len(master_words))
        if overlap > best_overlap and overlap >= 0.5:
            best_overlap = overlap
            best_url     = url

    return best_url


# ── Main sync function ────────────────────────────────────────────────────────

async def run_sheet_sync(
    subject: Optional[str] = None,
    skip_ppt_urls: bool = False,
) -> dict:
    """
    Full Stage 1 sync: read sheets → upsert hierarchy into Postgres.

    Parameters
    ----------
    subject       : If given, sync only this subject. Otherwise sync all.
    skip_ppt_urls : If True, skip master sheet PPT URL lookup (faster for testing).

    Returns
    -------
    Summary dict with counts.
    """
    print("=" * 60)
    print(f"[sheet_sync] Starting sync — subject={subject or 'ALL'}")
    print("=" * 60)

    # Step 1: Read topic list sheet
    sheet_data = read_topic_list_sheet(subject_filter=subject)

    # Step 2: Read PPT URLs from master sheet
    ppt_map: dict[str, dict[str, str]] = {}
    if not skip_ppt_urls:
        try:
            ppt_map = read_master_sheet_ppt_urls()
        except Exception as e:
            print(f"[sheet_sync] WARNING: Could not read master sheet: {e}")
            print("[sheet_sync] Continuing without PPT URLs — patch later with patch_ppt_urls()")

    # Step 3: Upsert into Postgres — batch in single transaction per subject
    stats = {"subjects": 0, "chapters": 0, "topics": 0, "ppt_found": 0, "ppt_missing": 0}

    from app.db.postgres import get_pool
    pool = get_pool()

    for tab_name, chapter_rows in sheet_data.items():
        print(f"\n[sheet_sync] Syncing '{tab_name}' to Postgres ({len(chapter_rows)} chapters)...")

        async with pool.acquire() as conn:
            async with conn.transaction():
                for chapter_row in chapter_rows:
                    subject_name = chapter_row["subject"]
                    chapter_name = chapter_row["chapter_name"]
                    unit         = chapter_row["unit"]
                    topics       = chapter_row["topics"]
                    sr_no        = chapter_row["sr_no"]

                    # Upsert subject
                    subject_id = await conn.fetchval(
                        """INSERT INTO subjects (name) VALUES ($1)
                           ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                           RETURNING id""",
                        subject_name,
                    )
                    stats["subjects"] += 1

                    # Find PPT URL
                    ppt_url = _find_ppt_url(ppt_map, subject_name, chapter_name)
                    if ppt_url:
                        stats["ppt_found"] += 1
                    else:
                        stats["ppt_missing"] += 1

                    # Upsert chapter
                    chapter_id = await conn.fetchval(
                        """INSERT INTO chapters (subject_id, name, unit, ppt_url, sheet_row_id)
                           VALUES ($1::uuid, $2, $3, $4, $5)
                           ON CONFLICT (subject_id, name)
                           DO UPDATE SET unit=$3, ppt_url=COALESCE($4, chapters.ppt_url),
                                         sheet_row_id=COALESCE($5, chapters.sheet_row_id)
                           RETURNING id""",
                        str(subject_id), chapter_name, unit or None, ppt_url, sr_no or None,
                    )
                    stats["chapters"] += 1

                    # Upsert topics (executemany for speed)
                    topic_data = []
                    for order_idx, topic_text in enumerate(topics):
                        topic_slug = _make_slug(subject_name, chapter_name, topic_text)
                        topic_data.append((str(chapter_id), topic_slug, topic_text, order_idx))

                    await conn.executemany(
                        """INSERT INTO topics (chapter_id, topic_slug, topic_text, order_index)
                           VALUES ($1::uuid, $2, $3, $4)
                           ON CONFLICT (chapter_id, topic_slug)
                           DO UPDATE SET topic_text=EXCLUDED.topic_text,
                                         order_index=EXCLUDED.order_index""",
                        topic_data,
                    )
                    stats["topics"] += len(topics)

                    ppt_flag = " [PPT ✓]" if ppt_url else ""
                    print(f"  ✓ '{chapter_name[:55]}' — {len(topics)} topics{ppt_flag}")

        print(f"[sheet_sync] '{tab_name}' done ✓")

    print(f"\n[sheet_sync] ✓ Done!")
    print(f"  Subjects : {stats['subjects']}")
    print(f"  Chapters : {stats['chapters']}")
    print(f"  Topics   : {stats['topics']}")
    print(f"  PPT URLs : {stats['ppt_found']} found, {stats['ppt_missing']} missing")

    return stats


async def patch_ppt_urls() -> None:
    """
    Standalone: re-read master sheet and update ppt_url for all chapters
    that currently have NULL ppt_url. Run this after fixing master sheet access.
    """
    from app.db.postgres import get_pool

    ppt_map = read_master_sheet_ppt_urls()
    pool = get_pool()

    async with pool.acquire() as conn:
        chapters = await conn.fetch(
            """
            SELECT c.id, c.name, s.name AS subject_name
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE c.ppt_url IS NULL
            """
        )

    updated = 0
    async with pool.acquire() as conn:
        for ch in chapters:
            ppt_url = _find_ppt_url(ppt_map, ch["subject_name"], ch["name"])
            if ppt_url:
                await conn.execute(
                    "UPDATE chapters SET ppt_url = $1 WHERE id = $2",
                    ppt_url, ch["id"],
                )
                updated += 1
                print(f"  [patch] Updated '{ch['name'][:50]}' — {ppt_url[:60]}")

    print(f"[patch_ppt_urls] Updated {updated} chapters")
