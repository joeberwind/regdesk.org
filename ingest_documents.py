"""Load documents into the stores: one store per client, one shared store for public material."""
from __future__ import annotations

import csv
import hashlib
import sys
from pathlib import Path

import docx2txt
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from loguru import logger

from clients import GLOBAL, load_files
from settings import settings
from stores import open_store

CLIENT_SPLIT = RecursiveCharacterTextSplitter(chunk_size=1500, chunk_overlap=200)
GLOBAL_SPLIT = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)


def read_pages(path: Path) -> list[tuple[str, str]]:
    """Return (place, text) pairs. The place is what a citation will show, such as "page 3"."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        from pypdf import PdfReader

        return [(f"page {n}", page.extract_text() or "") for n, page in enumerate(PdfReader(path).pages, 1)]
    if kind == ".docx":
        # Word files have no fixed pages, so their citations say so.
        return [("Word file, no page numbers", docx2txt.process(str(path)) or "")]
    if kind == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        return [(f"sheet {s.title}", "\n".join(
            " | ".join("" if c is None else str(c) for c in row) for row in s.iter_rows(values_only=True)))
            for s in book.worksheets]
    if kind == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as f:
            return [("CSV file", "\n".join(" | ".join(row) for row in csv.reader(f)))]
    raise ValueError(f"can't read {kind or 'this kind of'} files")


def ingest() -> dict[str, int]:
    """Load every listed file. Running it again replaces a file's passages, so nothing is doubled."""
    owners, totals = load_files(), {}
    if not owners:
        raise SystemExit(f"No files listed. Copy config/clients.example.yaml to {settings.clients_file}.")
    for path in sorted(p for p in settings.documents_dir.rglob("*") if p.is_file()):
        if path.name.startswith("."):
            continue
        owner = owners.get(path.name)
        if owner is None:
            logger.warning("Skipped a file that isn't in the client list")
            continue
        splitter = GLOBAL_SPLIT if owner == GLOBAL else CLIENT_SPLIT
        passages, ids = [], []
        for place, text in read_pages(path):
            for n, chunk in enumerate(splitter.split_text(text), 1):
                passages.append(Document(page_content=chunk, metadata={
                    "source": path.name, "place": place, "chunk": n, "owner": owner}))
                ids.append(hashlib.sha256(f"{path.name}|{place}|{n}".encode()).hexdigest())
        store = open_store(owner)
        old = store.get(where={"source": path.name}, include=[])["ids"]
        if old:
            store.delete(ids=old)
        if passages:
            store.add_documents(passages, ids=ids)
        else:
            logger.warning("A file had no readable text. Scanned PDFs need text recognition first.")
        totals[owner] = totals.get(owner, 0) + len(passages)
    return totals


if __name__ == "__main__":
    result = ingest()
    print(f"Saved {sum(result.values())} passages in {len(result)} stores.")
    sys.exit(0 if result else 1)
