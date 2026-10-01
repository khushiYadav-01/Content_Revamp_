"""
app/prep/extractor.py
──────────────────────
Text extraction from teacher's source materials (Section 5.1).

Supports:
  • PPTX  — python-pptx  (slide text + speaker notes)
  • PDF   — PyMuPDF / fitz  (all pages)
  • Plain text — passthrough

Test independently:
    cd backend
    python -c "
    from app.prep.extractor import extract_pptx, extract_pdf
    slides = extract_pptx('path/to/file.pptx')
    for s in slides[:2]: print(s)
    "
"""

import os
from pathlib import Path


# ── PPTX extraction ───────────────────────────────────────────────────────────

def extract_pptx(file_path: str) -> list[dict]:
    """
    Extract text and speaker notes from every slide.

    Returns
    -------
    list of dicts:
        slide_number : int   (1-indexed)
        text         : str   (all text shapes joined by newline)
        notes        : str   (speaker notes, empty string if absent)
    """
    try:
        from pptx import Presentation
    except ImportError:
        raise ImportError("python-pptx is required: pip install python-pptx")

    prs = Presentation(file_path)
    slides: list[dict] = []

    for i, slide in enumerate(prs.slides):
        text_parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text_parts.append(shape.text_frame.text.strip())

        notes = ""
        if slide.has_notes_slide:
            notes_frame = slide.notes_slide.notes_text_frame
            if notes_frame:
                notes = notes_frame.text.strip()

        slides.append({
            "slide_number": i + 1,
            "text":         "\n".join(t for t in text_parts if t),
            "notes":        notes,
        })

    return slides


# ── PDF extraction ────────────────────────────────────────────────────────────

def extract_pdf(file_path: str) -> str:
    """
    Extract all text from a PDF using PyMuPDF.

    Returns
    -------
    str — concatenated text from all pages.
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise ImportError("PyMuPDF is required: pip install PyMuPDF")

    doc = fitz.open(file_path)
    return "".join(page.get_text() for page in doc)


# ── Plain-text passthrough ────────────────────────────────────────────────────

def extract_txt(file_path: str) -> str:
    """Read a plain .txt file and return its contents."""
    with open(file_path, "r", encoding="utf-8") as f:
        return f.read()


# ── Auto-dispatch by extension ────────────────────────────────────────────────

def extract_file(file_path: str) -> str:
    """
    Convenience wrapper: auto-detect file type and return raw text string.
    For PPTX the slides are joined into one string, preserving slide structure.
    """
    ext = Path(file_path).suffix.lower()

    if ext in (".pptx", ".ppt"):
        slides = extract_pptx(file_path)
        parts: list[str] = []
        for slide in slides:
            block = f"[Slide {slide['slide_number']}]\n{slide['text']}"
            if slide["notes"]:
                block += f"\n[Notes] {slide['notes']}"
            parts.append(block)
        return "\n\n".join(parts)

    elif ext == ".pdf":
        return extract_pdf(file_path)

    elif ext == ".txt":
        return extract_txt(file_path)

    else:
        raise ValueError(
            f"Unsupported file type '{ext}'. "
            "Supported: .pptx, .ppt, .pdf, .txt"
        )
