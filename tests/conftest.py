"""Two made-up firms, with documents written here in each format RegDesk reads."""
import csv
import hashlib
import math
import re
import sys
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from settings import settings  # noqa: E402, I001  (first, so its privacy switches apply)
import access  # noqa: E402
import stores  # noqa: E402
from providers import llm_provider  # noqa: E402

CLIENTS = """
juniper-policy.docx: juniper_quay
juniper-supervision.pdf: juniper_quay
juniper-tools.xlsx: juniper_quay
tallow-manual.pdf: tallow_ridge
tallow-vendors.csv: tallow_ridge
public-records-rule.pdf: global_context
public-best-interest.docx: global_context
"""
ACCESS = """
consultants: [consultant@example.com]
client_domains:
  juniperquay.example: juniper_quay
  tallowridge.example: tallow_ridge
"""


def pdf(path, pages):
    """A tiny PDF with one line of text per page."""
    objects, kids = [], " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects += ["<< /Type /Catalog /Pages 2 0 R >>",
                f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
                "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 10 Tf 40 700 Td ({text}) Tj ET"
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 900 800] /Contents {5 + 2 * i} 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>",
                    f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += (f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer\n"
            f"<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode()
    path.write_bytes(out)


def word(path, *paragraphs):
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    doc.save(path)


class WordCountEmbedding:
    """Similar words give similar vectors. Repeatable, and needs no download."""

    def embed_query(self, text):
        vector = [0.0] * 512
        for token in re.findall(r"[a-z]+", text.lower()):
            vector[int(hashlib.md5(token.encode()).hexdigest(), 16) % 512] += 1
        size = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / size for v in vector]

    def embed_documents(self, texts):
        return [self.embed_query(t) for t in texts]


class StandInModel:
    name = "stand-in"

    def __init__(self):
        self.prompts = []

    def write(self, prompt):
        self.prompts.append(prompt)
        return "The principal reviews AI output before use. [1]"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A private folder for each test, with the made-up files listed but not loaded yet."""
    docs = tmp_path / "documents"
    docs.mkdir()
    word(docs / "juniper-policy.docx", "Juniper Quay staff use only approved artificial intelligence tools.",
         "A registered principal, Marisol Fenwick, reviews AI output before customers see it.")
    pdf(docs / "juniper-supervision.pdf", ["Juniper Quay branch inspections happen once a year.",
                                           "Juniper Quay saves AI prompts and records the same day."])
    book = Workbook()
    book.active.title = "Approved tools"
    book.active.append(["Tool", "Owner"])
    book.active.append(["Harborlight notes", "Juniper Quay operations"])
    book.save(docs / "juniper-tools.xlsx")
    pdf(docs / "tallow-manual.pdf", ["Tallow Ridge secret phrase is copper lantern. AI supervision records."])
    with (docs / "tallow-vendors.csv").open("w", newline="") as f:
        csv.writer(f).writerows([["Vendor", "Risk"], ["Tallow Ridge vendor Pinefield", "low"]])
    pdf(docs / "public-records-rule.pdf", ["Public rule: preserve records for three years.",
                                           "Public rule: keep an audit trail of electronic records."])
    word(docs / "public-best-interest.docx", "Public rule: a broker acts in the customer's best interest.")
    (tmp_path / "clients.yaml").write_text(CLIENTS)
    (tmp_path / "access.yaml").write_text(ACCESS)
    for name, value in {
        "documents_dir": docs, "vectorstore_dir": tmp_path / "vectorstore",
        "deliverables_dir": tmp_path / "deliverables", "archive_dir": tmp_path / "archive",
        "history_file": tmp_path / "history.jsonl", "clients_file": tmp_path / "clients.yaml",
        "access_file": tmp_path / "access.yaml", "model_path": tmp_path / "missing.gguf",
        "llm_provider": "local", "access_team_domain": "", "access_audience": "", "local_user": "",
        "api_token": "test-token", "lock_finalized": False}.items():
        monkeypatch.setattr(settings, name, value)
    fake = WordCountEmbedding()
    monkeypatch.setattr(stores, "embedding", lambda: fake)
    monkeypatch.chdir(ROOT)
    keys = access._keys
    llm_provider.get_model.cache_clear()
    keys.cache_clear()
    yield tmp_path
    llm_provider.get_model.cache_clear()
    keys.cache_clear()


@pytest.fixture
def loaded(workspace):
    from ingest_documents import ingest

    ingest()
    return workspace


@pytest.fixture
def model(monkeypatch):
    import rag_backend

    stand_in = StandInModel()
    monkeypatch.setattr(rag_backend, "get_model", lambda: stand_in)
    return stand_in
