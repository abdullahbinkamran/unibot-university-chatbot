"""PDF and TXT extraction -> simplified, clean, section-structured text.

Converts noisy PDF text (broken line wraps, repeated headers/footers, ligatures,
page numbers, hyphenation) into clean, predictable plain text that chunking and
TF-IDF retrieval can search accurately and fast.
"""
from __future__ import annotations

import os
import re
from collections import Counter

SIMPLIFIED_DIR = os.path.join("uploads", "simplified")

_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00a0": " ",
    "\u200b": "",
    "\uf0b7": "- ",
    "\u2022": "- ",
    "\u25cf": "- ",
    "\u25aa": "- ",
    "\u25ba": "- ",
}

_PAGE_NUM_RE = re.compile(
    r"^(?:page\s*\d+(?:\s*(?:of|/)\s*\d+)?|[-–—]?\s*\d{1,4}\s*[-–—]?|\d{1,3}\s*/\s*\d{1,3})$",
    re.I,
)
_BULLET_RE = re.compile(r"^(?:[-*]|\d{1,2}[.)]|[a-zA-Z][.)])\s+\S")
_KEY_VAL_RE = re.compile(r"^[^.!?]{2,45}:\s+\S")
_ROMAN_HEADING_RE = re.compile(r"^(?:[ivxlcdm]+|[IVXLCDM]+)[.)]\s+\S")
_KEYWORD_HEADING_RE = re.compile(
    r"^(?:chapter|lecture|unit|module|section|part|topic|objectives?|summary|overview|introduction|conclusion)\b",
    re.I,
)
_CODE_LINE_RE = re.compile(r"^(?: {4,}|\t)\S")


def _normalize_chars(text: str) -> str:
    for bad, good in _LIGATURES.items():
        text = text.replace(bad, good)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Rejoin words hyphenated across a line break: "admis-\nsion" -> "admission"
    text = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)
    return text


def _strip_repeated_headers_footers(pages: list[str]) -> list[str]:
    """Remove lines that repeat at the top/bottom of >=30% of pages (headers/footers) and page numbers."""
    if len(pages) < 2:
        cleaned_pages = []
        for p in pages:
            lines = [ln.strip() for ln in p.split("\n") if ln.strip() and not _PAGE_NUM_RE.match(ln.strip())]
            cleaned_pages.append("\n".join(lines))
        return cleaned_pages

    edge_counts: Counter[str] = Counter()
    page_lines: list[list[str]] = []
    for p in pages:
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in p.split("\n") if ln.strip()]
        page_lines.append(lines)
        edges = set(lines[:2] + lines[-2:])
        for e in edges:
            if len(e) <= 120:
                edge_counts[e] += 1

    min_repeat = max(2, int(len(pages) * 0.35 + 0.5))
    repeated = {ln for ln, cnt in edge_counts.items() if cnt >= min_repeat}

    out = []
    for lines in page_lines:
        kept = [
            ln for ln in lines
            if ln not in repeated and not _PAGE_NUM_RE.match(ln)
        ]
        out.append("\n".join(kept))
    return out


_NUMBERED_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)[A-Z][A-Za-z0-9 &/,()-]{2,70}$")


def _is_heading(line: str, next_line: str = "") -> bool:
    s = line.strip()
    if not s or len(s) > 85 or len(s.split()) > 10:
        return False
    if _CODE_LINE_RE.match(line):
        return False
    if s.endswith((".", "!", "?", ",")):
        return False
    if _NUMBERED_HEADING_RE.match(s) or _ROMAN_HEADING_RE.match(s) or _KEYWORD_HEADING_RE.match(s):
        return True
    if _BULLET_RE.match(s) or _KEY_VAL_RE.match(s):
        return False
    # ALL CAPS heading (at least 3 letters)
    letters = [c for c in s if c.isalpha()]
    if len(letters) >= 3 and s.upper() == s:
        return True
    # Heading ending with colon followed by content
    if s.endswith(":") and len(s.split()) <= 7 and next_line:
        return True
    # Short standalone line followed by a longer paragraph
    if next_line and len(s) <= 60 and len(next_line.strip()) > len(s) * 1.5 and len(s.split()) <= 8:
        return True
    # Title-case short standalone line (at least 2 words) without long numbers
    words = s.split()
    cap_words = sum(1 for w in words if w[0].isupper())
    if 2 <= len(words) <= 7 and cap_words >= len(words) - 1 and not re.search(r"\d{4,}", s):
        return True
    return False


def simplify_text(raw_text: str) -> str:
    """Turn raw extracted PDF/TXT text into clean paragraphs, headings, lists, and code blocks."""
    text = _normalize_chars(raw_text)
    raw_lines = text.split("\n")

    blocks: list[str] = []
    buf: list[str] = []
    code_buf: list[str] = []
    in_fenced_code = False

    def flush_buf():
        if buf:
            blocks.append(" ".join(buf))
            buf.clear()

    def flush_code():
        if code_buf:
            blocks.append("\n".join(code_buf))
            code_buf.clear()

    n = len(raw_lines)
    for i, raw_ln in enumerate(raw_lines):
        stripped = raw_ln.strip()

        # Fenced code blocks (```)
        if stripped.startswith("```"):
            flush_buf()
            if in_fenced_code:
                code_buf.append(raw_ln.rstrip())
                flush_code()
                in_fenced_code = False
            else:
                in_fenced_code = True
                code_buf.append(raw_ln.rstrip())
            continue

        if in_fenced_code:
            code_buf.append(raw_ln.rstrip())
            continue

        # Indented code lines (4+ spaces or tab)
        if _CODE_LINE_RE.match(raw_ln):
            flush_buf()
            code_buf.append(raw_ln.rstrip())
            continue
        elif code_buf:
            flush_code()

        ln = re.sub(r"[ \t]+", " ", raw_ln).strip()
        if not ln:
            flush_buf()
            continue

        # Preserve page markers inserted by PDF extractor
        if re.match(r"^\[Page \d+\]$", ln):
            flush_buf()
            blocks.append(ln)
            continue

        nxt = re.sub(r"[ \t]+", " ", raw_lines[i + 1]).strip() if i + 1 < n else ""
        if _is_heading(ln, nxt):
            flush_buf()
            heading = ln.rstrip(":").strip()
            blocks.append(f"## {heading}")
            continue
        if _BULLET_RE.match(ln) or _KEY_VAL_RE.match(ln):
            flush_buf()
            blocks.append(ln)
            continue
        if buf:
            prev = buf[-1]
            if prev.endswith((".", "!", "?")) and len(prev) < 60 and _KEY_VAL_RE.match(nxt):
                flush_buf()
        buf.append(ln)

    flush_buf()
    flush_code()

    cleaned: list[str] = []
    for b in blocks:
        # Preserve newlines/indentation in code blocks
        if b.startswith("```") or _CODE_LINE_RE.match(b):
            if b.strip() and (not cleaned or cleaned[-1] != b):
                cleaned.append(b)
            continue
        b = re.sub(r"[ \t]+", " ", b).strip()
        if not b:
            continue
        if cleaned and cleaned[-1] == b:
            continue
        cleaned.append(b)
    return "\n\n".join(cleaned)


def _extract_docx(path: str) -> str:
    """Extract paragraphs and table rows from a .docx file using built-in zipfile + XML."""
    import zipfile
    import xml.etree.ElementTree as ET

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find("w:body", ns)
    if body is None:
        return ""
    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            txt = "".join(t.text or "" for t in child.findall(".//w:t", ns)).strip()
            if txt:
                lines.append(txt)
        elif tag == "tbl":
            for row in child.findall(".//w:tr", ns):
                cells = [
                    "".join(t.text or "" for t in cell.findall(".//w:t", ns)).strip()
                    for cell in row.findall(".//w:tc", ns)
                ]
                cells = [c for c in cells if c]
                if cells:
                    lines.append(" | ".join(cells))
    return "\n\n".join(lines)


def extract_and_simplify(path: str) -> str:
    """Read a .pdf, .docx, or .txt file and return simplified structured text."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        pages = [_normalize_chars(page.extract_text() or "") for page in reader.pages]
        pages = _strip_repeated_headers_footers(pages)
        raw = "\n\n".join(f"[Page {i + 1}]\n{p}" for i, p in enumerate(pages) if p.strip())
    elif ext == ".docx":
        raw = _extract_docx(path)
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read()
    return simplify_text(raw)


def save_simplified_copy(doc_id: int, title: str, simplified_text: str) -> str:
    """Persist the simplified .txt version inside uploads/simplified for quick inspection/debugging."""
    os.makedirs(SIMPLIFIED_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:60] or "document"
    out_path = os.path.join(SIMPLIFIED_DIR, f"{doc_id}_{safe}.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(simplified_text)
    return out_path
