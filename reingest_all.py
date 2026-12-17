"""Re-ingest all existing active documents in the database using the new chunker.

Usage:
    python reingest_all.py
"""
from __future__ import annotations

import os
import repo
from knowledge_base import make_chunks, read_file
from pdf_simplifier import save_simplified_copy


def main() -> None:
    docs = repo.list_documents() if hasattr(repo, "list_documents") else repo._run(
        "SELECT document_id, title, file_path, is_active FROM DOCUMENTS WHERE is_active = 1",
        fetch="all",
    )
    if not docs:
        print("No active documents found.")
        return

    ok, skipped = 0, 0
    for doc in docs:
        doc_id = doc["document_id"]
        title = doc["title"]
        path = doc["file_path"]
        if not path or not os.path.exists(path):
            print(f"[SKIP] {doc_id} ({title}): file missing at {path}")
            skipped += 1
            continue
        try:
            repo.set_document_status(doc_id, "processing")
            simplified = read_file(path)
            chunks = make_chunks(simplified)
            if not chunks:
                raise ValueError("No readable text extracted")
            save_simplified_copy(doc_id, title, simplified)
            repo.replace_chunks(doc_id, chunks)
            repo.set_document_status(doc_id, "ready")
            print(f"[OK] {doc_id} ({title}): {len(chunks)} chunks")
            ok += 1
        except Exception as exc:
            repo.set_document_status(doc_id, "failed")
            print(f"[FAIL] {doc_id} ({title}): {exc}")
            skipped += 1

    print(f"Done. Re-ingested: {ok}, Skipped/Failed: {skipped}")


if __name__ == "__main__":
    main()
