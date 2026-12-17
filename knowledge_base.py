"""PDF/TXT ingestion -> simplified chunks -> dual TF-IDF + keyword coverage retrieval.
Maps to DOCUMENTS / DOCUMENT_CHUNKS tables and vw_ActiveChunks."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from pdf_simplifier import extract_and_simplify
from preprocess import clean_text, preprocess, preprocess_str

# Single configurable relevance thresholds (override via env vars)
RELEVANCE_THRESHOLD = float(os.getenv("KB_RELEVANCE_THRESHOLD", "0.25"))
RELATIVE_SCORE_RATIO = float(os.getenv("KB_RELATIVE_RATIO", "0.65"))
DEBUG_RETRIEVAL = os.getenv("KB_DEBUG", "false").strip().lower() in ("1", "true", "yes", "on")

GENERIC_QUERY_WORDS = {
    "university", "college", "campus", "institute", "student", "students",
    "info", "information", "detail", "details", "tell", "know", "want",
    "need", "give", "provide", "explain", "describe", "help", "available",
    "offer", "offered", "program", "programs", "course", "courses",
    "policy", "system", "procedure", "process", "much", "many", "when", "where",
}

_SECTION_PREFIX_RE = re.compile(r"^\[Section:\s*(.+?)(?:\s*\|\s*Page:\s*(\d+))?\]\n?", re.S)
_PAGE_ONLY_PREFIX_RE = re.compile(r"^\[Page:\s*(\d+)\]\n?", re.S)
_ABBREV = re.compile(r"\b(Rs|No|Dr|Mr|Mrs|Prof|e\.g|i\.e|etc|vs|U\.S|Ph\.D|B\.S|M\.S)\.", re.I)
_BROAD_QUERY_RE = re.compile(
    r"\b(summarize|summary|overview|explain\s+(?:this|the)\s+(?:lecture|chapter|document|notes?)|compare|list\s+all|all\s+topics)\b",
    re.I,
)
_LIST_ITEM_RE = re.compile(r"^(?:[-*•]|\d{1,2}[.)]|[a-zA-Z][.)]|[ivxlcdmIVXLCDM]+[.)])\s+\S")


@dataclass
class Chunk:
    chunk_id: int
    doc_title: str
    index: int
    text: str
    doc_type: str = "general"
    folder: str = "general"
    section: str = ""
    page: int | None = None
    body: str = ""

    def __post_init__(self):
        m = _SECTION_PREFIX_RE.match(self.text)
        if m:
            self.section = m.group(1).strip()
            self.page = int(m.group(2)) if m.group(2) else None
            self.body = self.text[m.end():].strip()
        else:
            mp = _PAGE_ONLY_PREFIX_RE.match(self.text)
            if mp:
                self.page = int(mp.group(1))
                self.body = self.text[mp.end():].strip()
            else:
                self.body = self.text.strip()
            self.section = ""


def read_file(path: str) -> str:
    """Extract and simplify text from a .pdf or .txt file."""
    return extract_and_simplify(path)


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    text = _ABBREV.sub(lambda m: m.group(1).replace(".", "") + "\u2024", text)
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}|\n(?=[-\u2022*]|\d+[.)])", text)
    return [p.strip().replace("\n", " ").replace("\u2024", ".") for p in parts if p and p.strip()]


def _format_chunk(section: str, body: str, page: int | None = None) -> str:
    body = body.strip()
    if section and page is not None:
        return f"[Section: {section} | Page: {page}]\n{body}"
    if section:
        return f"[Section: {section}]\n{body}"
    if page is not None:
        return f"[Page: {page}]\n{body}"
    return body


def _split_paragraphs_with_overlap(
    paragraphs: list[str],
    max_chars: int = 1200,
    overlap_ratio: float = 0.15,
) -> list[str]:
    """Group paragraphs into chunks up to max_chars, never splitting inside a list."""
    if not paragraphs:
        return []

    # Merge consecutive list items into atomic units so lists are never split mid-step
    units: list[str] = []
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        if units and _LIST_ITEM_RE.match(p):
            units[-1] = f"{units[-1]}\n{p}"
        else:
            units.append(p)

    overlap_chars = max(80, int(max_chars * overlap_ratio))
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0

    for u in units:
        add_len = len(u) + (2 if cur else 0)
        if cur and cur_len + add_len > max_chars:
            chunks.append("\n\n".join(cur))
            overlap_buf: list[str] = []
            ov_len = 0
            for prev_u in reversed(cur):
                if ov_len + len(prev_u) > overlap_chars and overlap_buf:
                    break
                overlap_buf.insert(0, prev_u)
                ov_len += len(prev_u) + 2
            cur = overlap_buf
            cur_len = sum(len(x) for x in cur) + max(0, (len(cur) - 1) * 2)
        cur.append(u)
        cur_len += add_len

    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


def make_chunks(
    text: str,
    max_section_chars: int = 1200,
    fallback_max_chars: int = 900,
    min_chunk_chars: int = 150,
    overlap_ratio: float = 0.15,
) -> list[str]:
    """Generic structure-aware chunking over simplified text.

    - One chunk = a heading plus its text.
    - Sections > 1200 chars split at paragraph ends with ~15% overlap, keeping heading on every part.
    - Documents without headings fall back to paragraph-based chunks of 500-1000 chars with overlap.
    - Preserves code blocks, lists, and indentation.
    - Merges chunks under ~150 chars into their neighbor.
    """
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return []

    has_headings = any(b.lstrip().startswith("## ") for b in blocks)
    raw_items: list[tuple[str, str, int | None]] = []  # (section, body, page)

    current_section = ""
    current_page: int | None = None
    sec_paras: list[str] = []
    sec_page: int | None = None

    def flush_section():
        if not sec_paras:
            return
        limit = max_section_chars if has_headings else fallback_max_chars
        parts = _split_paragraphs_with_overlap(sec_paras, max_chars=limit, overlap_ratio=overlap_ratio)
        for part in parts:
            raw_items.append((current_section, part, sec_page))
        sec_paras.clear()

    for blk in blocks:
        m_page = re.match(r"^\[Page (\d+)\]$", blk.strip())
        if m_page:
            current_page = int(m_page.group(1))
            if sec_page is None:
                sec_page = current_page
            continue

        if blk.lstrip().startswith("## "):
            flush_section()
            current_section = blk.lstrip()[3:].strip()
            sec_page = current_page
            continue

        if not sec_paras:
            sec_page = current_page
        sec_paras.append(blk)

    flush_section()

    # Merge tiny chunks (< min_chunk_chars) into their neighbor
    merged: list[tuple[str, str, int | None]] = []
    for sec, body, pg in raw_items:
        if len(body) < min_chunk_chars and merged:
            prev_sec, prev_body, prev_pg = merged[-1]
            # Prefer merging into previous chunk if same section or previous is small
            if prev_sec == sec or not prev_sec:
                merged[-1] = (prev_sec or sec, f"{prev_body}\n\n{body}", prev_pg or pg)
                continue
        merged.append((sec, body, pg))

    # If the very first chunk is tiny and there's a second chunk, merge it forward
    if len(merged) >= 2 and len(merged[0][1]) < min_chunk_chars:
        sec0, body0, pg0 = merged[0]
        sec1, body1, pg1 = merged[1]
        merged[1] = (sec1 or sec0, f"{body0}\n\n{body1}", pg0 or pg1)
        merged.pop(0)

    return [_format_chunk(sec, body, pg) for sec, body, pg in merged if body.strip()]


class KnowledgeBase:
    def __init__(self):
        self.chunks: list[Chunk] = []
        self.word_vec: TfidfVectorizer | None = None
        self.word_matrix = None
        self.char_vec: TfidfVectorizer | None = None
        self.char_matrix = None
        self.chunk_tokens: list[set[str]] = []

    def add_document(self, path: str, title: str | None = None, doc_type: str = "general"):
        title = title or path.replace("\\", "/").split("/")[-1]
        for i, t in enumerate(make_chunks(read_file(path))):
            self.chunks.append(Chunk(len(self.chunks) + 1, title, i, t, doc_type=doc_type))
        self._build()

    @staticmethod
    def _folder_from_path(file_path: str | None) -> str:
        if not file_path:
            return "general"
        parts = file_path.replace("\\", "/").strip("/").split("/")
        if len(parts) >= 3 and parts[0].lower() == "uploads":
            return parts[1].lower()
        return "general"

    def set_chunks(self, rows):
        """Load chunks from the DB view vw_ActiveChunks (list of dicts)."""
        self.chunks = [
            Chunk(
                r["chunk_id"],
                r["title"],
                r["chunk_index"],
                r["chunk_text"],
                doc_type=r.get("doc_type") or "general",
                folder=self._folder_from_path(r.get("file_path")),
            )
            for r in rows
        ]
        if self.chunks:
            self._build()
        else:
            self.word_vec = self.word_matrix = None
            self.char_vec = self.char_matrix = None
            self.chunk_tokens = []

    def _chunk_search_text(self, c: Chunk) -> str:
        return f"{c.doc_title} {c.section} {c.body}".strip()

    def _build(self):
        word_docs = [preprocess_str(self._chunk_search_text(c)) for c in self.chunks]
        char_docs = [clean_text(self._chunk_search_text(c)) for c in self.chunks]
        self.chunk_tokens = [set(d.split()) for d in word_docs]

        self.word_vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        self.word_matrix = self.word_vec.fit_transform(word_docs)

        self.char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self.char_matrix = self.char_vec.fit_transform(char_docs)

    @staticmethod
    def _specific_tokens(query: str) -> set[str]:
        all_toks = preprocess(query)
        specific = [t for t in all_toks if t not in GENERIC_QUERY_WORDS and len(t) >= 2]
        return set(specific if specific else all_toks)

    def search(
        self,
        query: str,
        k: int = 3,
        preferred_doc_types: set[str] | None = None,
        allowed_folders: set[str] | None = None,
        preferred_folders: set[str] | None = None,
        debug: bool | None = None,
    ):
        """Hybrid keyword retrieval with relative + absolute score cutoffs.
        Returns list of (Chunk, combined_score) sorted descending.
        """
        if not self.chunks or self.word_vec is None or self.char_vec is None:
            return []

        q_pre = preprocess_str(query)
        q_clean = clean_text(query)
        if not q_pre and not q_clean:
            return []

        is_broad = bool(_BROAD_QUERY_RE.search(query))
        effective_k = 6 if is_broad else min(max(k, 1), 3)
        show_debug = DEBUG_RETRIEVAL if debug is None else debug

        word_sims = cosine_similarity(self.word_vec.transform([q_pre]), self.word_matrix).ravel()
        char_sims = cosine_similarity(self.char_vec.transform([q_clean]), self.char_matrix).ravel()
        spec_toks = self._specific_tokens(query)
        n_spec = max(1, len(spec_toks))

        scored: list[tuple[Chunk, float, str]] = []
        for idx, chunk in enumerate(self.chunks):
            if allowed_folders is not None and chunk.folder not in allowed_folders:
                continue
            w_sim = float(word_sims[idx])
            c_sim = float(char_sims[idx])
            overlap = len(spec_toks & self.chunk_tokens[idx])
            coverage = overlap / n_spec if spec_toks else 0.0
            kw_score = 0.60 * w_sim + 0.18 * c_sim + 0.22 * coverage

            if spec_toks and overlap == 0 and c_sim < 0.30:
                continue
            if w_sim < 0.11 and coverage < 0.45:
                continue

            type_bonus = 0.04 if (preferred_doc_types and chunk.doc_type in preferred_doc_types) else 0.0
            folder_bonus = 0.06 if (preferred_folders and chunk.folder in preferred_folders) else 0.0
            score = kw_score + type_bonus + folder_bonus
            scored.append((chunk, score, f"w={w_sim:.3f}, c={c_sim:.3f}, cov={coverage:.2f}"))

        scored.sort(key=lambda item: item[1], reverse=True)
        if not scored:
            return []

        best_score = scored[0][1]
        min_rel = RELATIVE_SCORE_RATIO * best_score
        results: list[tuple[Chunk, float]] = []
        seen_ids: set[int] = set()

        for chunk, score, detail in scored:
            if chunk.chunk_id in seen_ids:
                continue
            keep = score >= RELEVANCE_THRESHOLD and score >= min_rel and len(results) < effective_k
            if show_debug:
                status = "KEPT" if keep else "DROPPED"
                print(
                    f"[KB_DEBUG] {status} | doc={chunk.doc_title!r} sec={chunk.section!r} "
                    f"idx={chunk.index} score={score:.3f} ({detail}) "
                    f"[min_abs={RELEVANCE_THRESHOLD:.2f}, min_rel={min_rel:.3f}]"
                )
            if keep:
                seen_ids.add(chunk.chunk_id)
                results.append((chunk, score))

        return results

    def best_sentences(self, query: str, chunk: Chunk, n: int = 3) -> str | None:
        """Extractive answer: pick sentences in the chunk that genuinely match the query.
        Returns None if no sentence has meaningful query overlap (prevents junk replies)."""
        sents = split_sentences(chunk.body)
        if not sents:
            return None

        spec_toks = self._specific_tokens(query)
        q_pre = preprocess_str(query)
        section_toks = set(preprocess(f"{chunk.doc_title} {chunk.section}"))
        # If the section/title already carries some specific tokens (e.g. "BSCS Fee Structure"),
        # sentences inside that section only need to match the remaining tokens (or any token).
        remaining_toks = spec_toks - section_toks

        if self.word_vec is not None:
            q_vec = self.word_vec.transform([q_pre])
            s_vecs = self.word_vec.transform([preprocess_str(s) for s in sents])
            sims = cosine_similarity(q_vec, s_vecs).ravel()
        else:
            sims = np.zeros(len(sents))

        scored: list[tuple[int, float]] = []
        for i, s in enumerate(sents):
            s_toks = set(preprocess(s))
            direct_hits = len(spec_toks & s_toks)
            rem_hits = len(remaining_toks & s_toks) if remaining_toks else direct_hits
            sim = float(sims[i])
            if direct_hits == 0 and rem_hits == 0 and sim < 0.16:
                continue
            total = sim + 0.15 * direct_hits + 0.10 * rem_hits
            scored.append((i, total))

        if not scored:
            return None

        scored.sort(key=lambda x: x[1], reverse=True)
        keep_indices = sorted(i for i, _ in scored[:n])
        return " ".join(sents[i] for i in keep_indices)
