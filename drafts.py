"""Word files with their sources, and finalizing: hashes, owner-only files and an optional lock."""
from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX

from citations import CHECK_SOURCE, NO_SOURCE
from rag_backend import KINDS, Result
from settings import settings

MARKERS = re.compile(f"({re.escape(NO_SOURCE)}|{re.escape(CHECK_SOURCE)})")
NOTICE = "Draft for review. Not legal advice. A qualified person must check it before use."


def source_line(source: dict) -> str:
    return f"[{source['number']}] {source['file']}, {source['place']}" + (
        " (public library)" if source["shared"] else "")


def write_word(result: Result, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    doc.add_heading(KINDS[result.kind], 0)
    doc.add_paragraph(f"Client: {result.client_id}")
    doc.add_paragraph(NOTICE)
    if result.summary:
        doc.add_paragraph(result.summary)
    for line in result.text.splitlines():
        paragraph = doc.add_paragraph()
        for piece in MARKERS.split(line):
            run = paragraph.add_run(piece)
            if piece in (NO_SOURCE, CHECK_SOURCE):
                run.bold, run.font.highlight_color = True, WD_COLOR_INDEX.YELLOW
    doc.add_heading("Sources", 1)
    if not result.sources:
        doc.add_paragraph("None. No documents were found, so nothing above is supported.")
    for source in result.sources:
        doc.add_paragraph(source_line(source))
    doc.save(path)
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def finalize(word: Path, record: dict, reviewer: str) -> dict:
    """File a reviewed draft: copy it, record how it was made, hash both files, restrict and lock them."""
    if not reviewer.strip():
        raise ValueError("a reviewer's name is needed")
    now = datetime.now(UTC)
    folder = settings.archive_dir / record["client_id"] / now.strftime("%Y-%m-%d") / record["job_id"]
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    final, provenance, sums = folder / "draft.docx", folder / "provenance.json", folder / "SHA256SUMS"
    final.write_bytes(Path(word).read_bytes())
    provenance.write_text(json.dumps({
        **record, "organization": settings.org_name, "reviewer": reviewer.strip(),
        "finalized_at": now.isoformat(timespec="seconds"), "draft_sha256": sha256(final)}, indent=2),
        encoding="utf-8")
    sums.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in (final, provenance)), encoding="utf-8")
    for path in (final, provenance, sums):
        path.chmod(0o400 if settings.lock_finalized else 0o600)
        if settings.lock_finalized and platform.system() == "Darwin":
            subprocess.run(["chflags", "uchg", str(path)], check=True)
    return {"folder": str(folder), "locked": settings.lock_finalized,
            "draft_sha256": sha256(final), "provenance_sha256": sha256(provenance)}


def unchanged(folder: Path) -> bool:
    """True if the filed draft and its record still match the hashes saved with them."""
    lines = (Path(folder) / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    return bool(lines) and all(sha256(Path(folder) / n) == h for h, n in (x.split("  ", 1) for x in lines))
