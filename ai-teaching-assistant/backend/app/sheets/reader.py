"""
app/sheets/reader.py
─────────────────────
Google Sheets reader for the two-level sheet structure.

MASTER SHEET STRUCTURE  (tab: 'PPT CONTENT TEAM')
──────────────────────
  Col A: SN
  Col B: Batch
  Col C: Subject          ← we use this
  Col D: Type
  Col E: Link             ← smart-chip / rich-link pointing to a sub-sheet
                            mimeType: application/vnd.google-apps.ritz  (Sheet)
                            mimeType: application/vnd.google-apps.punch (Slides)

HOW LINKS ARE STORED
─────────────────────
Google Sheets stores links as "Smart Chips" (rich links), NOT as the
standard hyperlink field. They live in:
  cell["chipRuns"][i]["chip"]["richLinkProperties"]["uri"]

mimeType key:
  "application/vnd.google-apps.ritz"  → Google Sheets  (sub-sheet)
  "application/vnd.google-apps.punch" → Google Slides  (direct PPT on master)
  ""                                  → plain chip with no meaningful URI

SUB-SHEET STRUCTURE  (varies per subject, auto-detected)
─────────────────────
  Typical columns: Chapter Name | ... | Final File By Content (PPT link)
  PPT links also stored as chipRuns with mime punch.
"""

import os
import re
from typing import NamedTuple

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from dotenv import load_dotenv

load_dotenv()

# ── Auth ──────────────────────────────────────────────────────────────────────
_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

_KEY_PATH = os.getenv(
    "GOOGLE_SERVICE_ACCOUNT_KEY_PATH",
    "credentials/service-account-key.json",
)

# ── MIME types ────────────────────────────────────────────────────────────────
_MIME_SHEET  = "application/vnd.google-apps.ritz"   # Google Sheets
_MIME_SLIDES = "application/vnd.google-apps.punch"  # Google Slides


# ── Data classes ──────────────────────────────────────────────────────────────

class SubSheetRow(NamedTuple):
    subject:      str   # e.g. "History"
    chapter:      str   # e.g. "Chapter 3 – Revolt of 1857"
    ppt_url:      str   # Google Slides URL (public)
    sub_sheet_id: str   # Sheets ID this row came from (or "master")


# ── Sheets API client ─────────────────────────────────────────────────────────

def _build_service():
    creds = service_account.Credentials.from_service_account_file(
        _KEY_PATH, scopes=_SCOPES,
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


# ── Sheet ID / GID parsers ────────────────────────────────────────────────────

def extract_sheet_id(url: str) -> str | None:
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url)
    return m.group(1) if m else None


def extract_gid(url: str) -> str | None:
    m = re.search(r"[#&?]gid=(\d+)", url)
    return m.group(1) if m else None


# ── Cell helpers ──────────────────────────────────────────────────────────────

def _cell_text(cell: dict) -> str:
    return (cell.get("formattedValue") or "").strip()


def _chip_uris(cell: dict) -> list[tuple[str, str]]:
    """
    Return list of (uri, mimeType) from all chipRuns in a cell.
    Skips entries with empty uri.
    """
    results = []
    for run in cell.get("chipRuns", []):
        props = run.get("chip", {}).get("richLinkProperties", {})
        uri  = props.get("uri", "").strip()
        mime = props.get("mimeType", "").strip()
        if uri:
            results.append((uri, mime))
    return results


def _cell_any_link(cell: dict) -> str:
    """
    Return the first useful URL from a cell regardless of how it's stored:
      1. chipRuns (Smart Chip) — Google's current format
      2. cell.hyperlink — classic hyperlink field
      3. =HYPERLINK() formula
    """
    # 1. Smart chip
    for uri, mime in _chip_uris(cell):
        if uri:
            return uri
    # 2. Classic hyperlink field
    hl = cell.get("hyperlink", "").strip()
    if hl:
        return hl
    # 3. =HYPERLINK() formula
    formula = cell.get("userEnteredValue", {}).get("formulaValue", "")
    if formula:
        m = re.search(r'HYPERLINK\s*\(\s*"([^"]+)"', formula, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def _get_grid(service, spreadsheet_id: str, range_str: str) -> list[list[dict]]:
    """Fetch cell data including chipRuns for a range."""
    resp = service.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        ranges=[range_str],
        includeGridData=True,
        # Request only the fields we actually use — reduces response size and
        # avoids the "Amplification ratio exceeds limit" error on large sheets.
        fields=(
            "sheets.data.rowData.values("
            "formattedValue,hyperlink,"
            "userEnteredValue.formulaValue,"
            "userEnteredValue.stringValue,"
            "chipRuns.chip.richLinkProperties"
            ")"
        ),
    ).execute()
    return [
        row.get("values", [])
        for row in resp["sheets"][0]["data"][0].get("rowData", [])
    ]


# ── Step 1: Master Sheet ──────────────────────────────────────────────────────

def read_master_sheet(master_sheet_id: str) -> list[dict]:
    """
    Read the Master Sheet and return subject entries.

    Handles two cases in the Link column (col E):
      a) chipRun with mime=ritz  → sub-sheet URL
      b) chipRun with mime=punch → direct Slides file on master row

    Returns
    -------
    list of dicts:
        subject       : str
        sub_sheet_url : str   (Google Sheets URL)
        sub_sheet_id  : str   (extracted spreadsheet ID)
        gid           : str | None
        direct_ppt    : str | None  (set when the link is a direct Slides file)
    """
    service = _build_service()

    # Always read the tab named 'PPT CONTENT TEAM'
    # (probed and confirmed as the correct tab name)
    TAB = "PPT CONTENT TEAM"
    rows = _get_grid(service, master_sheet_id, f"'{TAB}'!A1:E200")

    if not rows:
        return []

    # Row 0 is the header: SN | Batch | Subject | Type | Link
    # Data starts at row 1
    SUBJECT_COL = 2   # col C
    LINK_COL    = 4   # col E

    entries = []
    for r_idx, row in enumerate(rows[1:], start=2):   # 1-indexed like the sheet
        if len(row) <= max(SUBJECT_COL, LINK_COL):
            continue

        subject = _cell_text(row[SUBJECT_COL])
        if not subject:
            continue

        link_cell  = row[LINK_COL]
        chip_links = _chip_uris(link_cell)

        if not chip_links:
            fallback = _cell_any_link(link_cell)
            if not fallback:
                print(f"  [reader] SKIP row {r_idx} '{subject}' — no link")
                continue
            chip_links = [(fallback, "")]

        for uri, mime in chip_links:
            if not uri:
                continue

            if _MIME_SLIDES in mime or "presentation" in uri:
                # Direct PPT on the master sheet row (e.g. "Ecology ppt")
                entries.append({
                    "subject":       subject,
                    "sub_sheet_url": None,
                    "sub_sheet_id":  None,
                    "gid":           None,
                    "direct_ppt":    uri,
                })
                print(f"  [reader] ✓ '{subject}' — direct PPT: {uri[:60]}")

            elif _MIME_SHEET in mime or "spreadsheets" in uri:
                sheet_id = extract_sheet_id(uri)
                if not sheet_id:
                    print(f"  [reader] SKIP '{subject}' — can't parse sheet ID from {uri!r}")
                    continue
                entries.append({
                    "subject":       subject,
                    "sub_sheet_url": uri,
                    "sub_sheet_id":  sheet_id,
                    "gid":           extract_gid(uri),
                    "direct_ppt":    None,
                })
                print(f"  [reader] ✓ '{subject}' — sub-sheet: {sheet_id}")
            # else: empty mime chip, skip

    return entries


# ── Step 2: Sub-Sheet ─────────────────────────────────────────────────────────

def read_sub_sheet(
    subject:      str,
    sub_sheet_id: str,
    gid:          str | None = None,
) -> list[SubSheetRow]:
    """
    Read one subject's sub-sheet and return rows that have a PPT link.

    PPT links are stored as chipRuns with mime punch (Google Slides).
    Rows where the PPT chip is absent are skipped.

    Returns list[SubSheetRow].
    """
    service = _build_service()

    try:
        meta = service.spreadsheets().get(spreadsheetId=sub_sheet_id).execute()
    except HttpError as e:
        raise PermissionError(
            f"Cannot access sub-sheet {sub_sheet_id} for '{subject}'. "
            f"Share it with {_get_service_email()} (Viewer). Details: {e}"
        )

    # Resolve tab name from GID or use first tab
    tab_title = None
    for tab in meta["sheets"]:
        if gid and str(tab["properties"]["sheetId"]) == str(gid):
            tab_title = tab["properties"]["title"]
            break
    if not tab_title:
        tab_title = meta["sheets"][0]["properties"]["title"]

    rows = _get_grid(service, sub_sheet_id, f"'{tab_title}'!A1:Z500")
    if not rows:
        return []

    # ── Detect columns from header row ───────────────────────────────────────
    header = [_cell_text(c).lower() for c in rows[0]]

    chapter_col = _find_col(header, ("chapter", "topic", "name", "unit", "subject"), default=0)
    ppt_col     = _find_col(header, ("final file", "ppt", "file by content",
                                      "content", "presentation", "link", "url"),
                             default=None)

    # If header match fails, scan first 10 data rows for a column with punch chips
    if ppt_col is None:
        ppt_col = _find_ppt_col_by_data(rows[1:10])
    if ppt_col is None:
        ppt_col = len(header) - 1   # absolute fallback: last col

    print(f"  [reader] '{tab_title}'  chapter_col={chapter_col}"
          f"({header[chapter_col] if chapter_col < len(header) else '?'})  "
          f"ppt_col={ppt_col}"
          f"({header[ppt_col] if ppt_col < len(header) else '?'})")

    results: list[SubSheetRow] = []
    for row in rows[1:]:
        if len(row) <= max(chapter_col, ppt_col):
            continue

        chapter = _cell_text(row[chapter_col])
        if not chapter:
            continue

        ppt_cell = row[ppt_col]

        # Look for a Slides chip first, then any link
        ppt_url = ""
        for uri, mime in _chip_uris(ppt_cell):
            if _MIME_SLIDES in mime or "presentation" in uri or "drive" in uri:
                ppt_url = uri
                break
        if not ppt_url:
            ppt_url = _cell_any_link(ppt_cell)

        if not ppt_url:
            continue   # no PPT link → skip silently

        results.append(SubSheetRow(
            subject=subject,
            chapter=chapter,
            ppt_url=ppt_url,
            sub_sheet_id=sub_sheet_id,
        ))
        print(f"  [reader]   ✓ '{chapter[:50]}'")

    return results


# ── Combined ──────────────────────────────────────────────────────────────────

def read_all_chapters(master_sheet_id: str) -> list[SubSheetRow]:
    """
    Walk the full two-level structure and return every chapter with a PPT link.
    Direct PPTs on the master row are returned as single-chapter entries.
    """
    entries = read_master_sheet(master_sheet_id)
    all_rows: list[SubSheetRow] = []

    for entry in entries:
        subject = entry["subject"]

        # Direct PPT on master row
        if entry.get("direct_ppt"):
            all_rows.append(SubSheetRow(
                subject=subject,
                chapter=subject,
                ppt_url=entry["direct_ppt"],
                sub_sheet_id="master",
            ))
            continue

        # Sub-sheet
        print(f"\n  [reader] Reading sub-sheet for '{subject}' ...")
        if not entry.get("sub_sheet_id"):
            print(f"  [reader] SKIP '{subject}' — no sub_sheet_id")
            continue
        try:
            rows = read_sub_sheet(subject, entry["sub_sheet_id"], entry.get("gid"))
            all_rows.extend(rows)
            print(f"  [reader] → {len(rows)} chapter(s)")
        except PermissionError as exc:
            print(f"  [reader] PERMISSION ERROR: {exc}")
        except Exception as exc:
            print(f"  [reader] ERROR '{subject}': {exc}")

    return all_rows


# ── Helpers ───────────────────────────────────────────────────────────────────

def _find_col(headers: list[str], keywords: tuple, default) -> int | None:
    for i, h in enumerate(headers):
        if any(k in h for k in keywords):
            return i
    return default


def _find_ppt_col_by_data(sample_rows: list[list[dict]]) -> int | None:
    """Scan sample rows for a column that contains punch-mime chips."""
    for row in sample_rows:
        for c_idx, cell in enumerate(row):
            for uri, mime in _chip_uris(cell):
                if _MIME_SLIDES in mime or "presentation" in uri:
                    return c_idx
    return None


def _get_service_email() -> str:
    """Read the service account email from the key file (for error messages)."""
    try:
        import json
        with open(_KEY_PATH) as f:
            return json.load(f).get("client_email", "the service account")
    except Exception:
        return "the service account"
