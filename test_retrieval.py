"""Generic retrieval test script for any uploaded document.

Usage:
    python test_retrieval.py <path_to_doc> "<question1>" "<question2>" ...
"""
from __future__ import annotations

import sys
from knowledge_base import KnowledgeBase


def test_document(doc_path: str, questions: list[str]) -> None:
    kb = KnowledgeBase()
    kb.add_document(doc_path)
    print(f"Loaded '{doc_path}' -> {len(kb.chunks)} chunks\n" + "=" * 60)

    for q in questions:
        print(f"\nQ: {q}")
        hits = kb.search(q, k=5, debug=True)
        if not hits:
            print("  -> No relevant chunks above threshold.")
            continue
        for i, (chunk, score) in enumerate(hits, 1):
            preview = chunk.body[:300].replace("\n", " ")
            print(f"  [{i}] score={score:.3f} | sec={chunk.section!r} | page={chunk.page} | {preview}...")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print('Usage: python test_retrieval.py <path_to_doc> "<question1>" "<question2>" ...')
        sys.exit(1)
    test_document(sys.argv[1], sys.argv[2:])
