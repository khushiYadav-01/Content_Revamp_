"""
app/sheets/downloader.py
─────────────────────────
Download a publicly shared Google Slides / Drive file as .pptx.

PUBLIC EXPORT URL PATTERN
──────────────────────────
Google Slides files that are "Anyone with the link can view" can be
exported as PPTX without any OAuth token:

    https://docs.google.com/presentation/d/{FILE_ID}/export/pptx

For Drive files (uploaded .pptx already):
    https://drive.google.com/uc?export=download&id={FILE_ID}

We try the Slides export URL first; if that fails (e.g. it's a raw Drive
file), we fall back to the Drive download URL.

DOWNLOAD CACHE
──────────────
Files are cached under backend/downloads/{safe_name}.pptx so re-running
the pipeline doesn't re-download unchanged files.
Set FORCE_REDOWNLOAD=true in .env to bypass the cache.
"""

import os
import re
import hashlib
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────
_DOWNLOAD_DIR   = Path(os.getenv("PPT_DOWNLOAD_DIR", "downloads"))
_FORCE_RELOAD   = os.getenv("FORCE_REDOWNLOAD", "false").lower() == "true"
_REQUEST_TIMEOUT = 60   # seconds

# ── URL builders ──────────────────────────────────────────────────────────────

def is_publicly_accessible(ppt_url: str) -> tuple[bool, str]:
    """
    Check if a file can be downloaded without authentication.

    Handles three cases:
      1. Clean PPTX response          → immediately accessible
      2. Google's confirm-download HTML → accessible but needs confirm step
      3. 404 / 410 / 403              → file deleted, private, or missing
    """
    file_id = extract_file_id(ppt_url)
    if not file_id:
        return False, "cannot extract file ID from URL"

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})

    for url in [_slides_export_url(file_id), _drive_download_url(file_id)]:
        try:
            r  = session.get(url, timeout=15, allow_redirects=True, stream=True)
            ct = r.headers.get("Content-Type", "")
            # Clean PPTX binary
            if r.status_code == 200 and "html" not in ct:
                return True, ""
            # Google's virus-scan / large-file confirm page — file is accessible
            # but needs the confirm cookie flow (handled in download_pptx)
            if r.status_code == 200 and "text/html" in ct:
                body = r.text[:4096]
                if "confirm" in body or "download_warning" in body or "Google Drive" in body:
                    return True, ""   # accessible via confirm flow
            # 4xx means truly gone or permission denied
        except Exception:
            continue

    return False, "file is private or not publicly shared (requires 'Anyone with the link' access)"


def _slides_export_url(file_id: str) -> str:
    return f"https://docs.google.com/presentation/d/{file_id}/export/pptx"


def _drive_download_url(file_id: str) -> str:
    return f"https://drive.google.com/uc?export=download&id={file_id}"


# ── File ID extraction ────────────────────────────────────────────────────────

def extract_file_id(url: str) -> str | None:
    """
    Extract the Google file ID from any Google Slides / Drive URL.

    Handles:
      https://docs.google.com/presentation/d/{ID}/edit
      https://drive.google.com/file/d/{ID}/view
      https://drive.google.com/open?id={ID}
    """
    m = re.search(r"/d/([a-zA-Z0-9_-]{20,})", url)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]{20,})", url)
    return m.group(1) if m else None


# ── Safe filename ─────────────────────────────────────────────────────────────

def _safe_filename(subject: str, chapter: str, file_id: str) -> str:
    """
    Build a filesystem-safe filename from subject + chapter.
    Appends an 8-char hash of the file_id to avoid collisions.
    """
    def clean(s: str) -> str:
        return re.sub(r"[^\w\s-]", "", s).strip().replace(" ", "_")[:50]

    short_hash = hashlib.md5(file_id.encode()).hexdigest()[:8]
    return f"{clean(subject)}__{clean(chapter)}__{short_hash}.pptx"


# ── Core download ─────────────────────────────────────────────────────────────

def download_pptx(
    ppt_url:  str,
    subject:  str,
    chapter:  str,
    *,
    force:    bool = False,
) -> str:
    """
    Download a public Google Slides file as .pptx and return the local path.

    Parameters
    ----------
    ppt_url : The Google Slides / Drive URL from the sheet
    subject : Used for the local filename (e.g. "History")
    chapter : Used for the local filename (e.g. "Chapter 3 Revolt 1857")
    force   : If True, re-download even if the file is already cached

    Returns
    -------
    str — absolute path to the downloaded .pptx file

    Raises
    ------
    RuntimeError  if download fails after both URL patterns
    """
    _DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    file_id = extract_file_id(ppt_url)
    if not file_id:
        raise ValueError(f"Cannot extract file ID from URL: {ppt_url!r}")

    filename  = _safe_filename(subject, chapter, file_id)
    dest_path = _DOWNLOAD_DIR / filename

    # ── Cache hit ────────────────────────────────────────────────────────────
    if dest_path.exists() and not force and not _FORCE_RELOAD:
        print(f"  [downloader] Cache hit  → {dest_path.name}")
        return str(dest_path.resolve())

    # ── Try Slides export URL first ──────────────────────────────────────────
    urls_to_try = [
        ("Slides export", _slides_export_url(file_id)),
        ("Drive download", _drive_download_url(file_id)),
    ]

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})

    for label, url in urls_to_try:
        try:
            print(f"  [downloader] Trying {label}: {url}")
            resp = session.get(url, timeout=_REQUEST_TIMEOUT, stream=True)

            content_type = resp.headers.get("Content-Type", "")

            # Handle 410 Gone / 404 Not Found — file deleted, skip immediately
            if resp.status_code in (404, 410):
                print(f"  [downloader] {label} → HTTP {resp.status_code} (file deleted/gone) — trying next")
                continue

            if resp.status_code == 200 and "text/html" in content_type:
                # Google confirm page — follow the confirm flow
                confirm_url = _handle_drive_confirm(resp, url)
                if confirm_url:
                    print(f"  [downloader] Following confirm URL …")
                    resp = session.get(confirm_url, timeout=_REQUEST_TIMEOUT, stream=True)
                    content_type = resp.headers.get("Content-Type", "")
                    if "text/html" in content_type:
                        print(f"  [downloader] Still HTML after confirm — trying next")
                        continue
                else:
                    print(f"  [downloader] {label} returned HTML (no permission / deleted) — trying next")
                    continue

            resp.raise_for_status()

            # Write to disk in chunks
            with open(dest_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        f.write(chunk)

            size_kb = dest_path.stat().st_size // 1024
            print(f"  [downloader] ✓ Downloaded ({size_kb} KB) → {dest_path.name}")
            return str(dest_path.resolve())

        except requests.RequestException as exc:
            print(f"  [downloader] {label} failed: {exc}")
            continue

    raise RuntimeError(
        f"Failed to download PPT for '{chapter}' ({subject}). "
        f"Tried both Slides export and Drive download URLs for file_id={file_id}"
    )


def _handle_drive_confirm(resp: requests.Response, original_url: str) -> str | None:
    """
    Google Drive shows a virus-scan / large-file confirm page before download.
    Two patterns exist:
      Old: ?confirm=XXXXX  in the HTML body
      New: sets download_warning_* cookie; use &confirm=t in the URL

    Returns a confirmed download URL, or None if the page isn't a confirm page.
    """
    text = resp.text[:8192]

    # Pattern 1: explicit confirm token in page body or URL
    m = re.search(r'[?&]confirm=([0-9A-Za-z_-]+)', text)
    if m:
        confirm_token = m.group(1)
        file_id_m = re.search(r"id=([a-zA-Z0-9_-]{20,})", original_url)
        if file_id_m:
            fid = file_id_m.group(1)
            return (f"https://drive.google.com/uc?export=download"
                    f"&id={fid}&confirm={confirm_token}")

    # Pattern 2: modern cookie-based flow — just append confirm=t
    # Drive sets the download_warning cookie automatically via the session
    if ("download_warning" in text or "confirm" in text.lower()
            or "virus scan" in text.lower() or "Google Drive" in text):
        file_id_m = re.search(r"/d/([a-zA-Z0-9_-]{20,})", original_url)
        if not file_id_m:
            file_id_m = re.search(r"id=([a-zA-Z0-9_-]{20,})", original_url)
        if file_id_m:
            fid = file_id_m.group(1)
            return (f"https://drive.google.com/uc?export=download"
                    f"&id={fid}&confirm=t")

    return None
