"""Turn the sample text into the PDF, Word, Excel and CSV files RegDesk reads.

The two firms are made up. The rules are public text from ecfr.gov."""
import csv
import shutil
import textwrap
from pathlib import Path

from docx import Document
from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
WORD = {"juniper-ai-policy", "tallow-ai-policy"}
EXCEL = {"juniper-approved-tools"}


def pdf(path: Path, pages: list[list[str]]) -> None:
    """A plain PDF: one list of lines per page."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, lines in enumerate(pages):
        shown = b"".join(b"(" + line.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(")
                         .replace(b")", b"\\)") + b") Tj T*\n" for line in lines)
        stream = b"BT /F1 10 Tf 14 TL 60 740 Td\n" + shown + b"ET"
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>".encode(),
                    f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    table = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += (f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer\n"
            f"<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode()
    path.write_bytes(out)


def paragraphs(path: Path) -> list[str]:
    return [p.strip().lstrip("#> ").strip() for p in path.read_text(encoding="utf-8").split("\n\n") if p.strip()]


def build(out: Path = HERE / "documents") -> Path:
    out.mkdir(exist_ok=True)
    for path in sorted((HERE / "text").rglob("*")):
        if path.suffix == ".csv" and path.stem in EXCEL:
            book = Workbook()
            with path.open(newline="", encoding="utf-8") as f:
                for row in csv.reader(f):
                    book.active.append(row)
            book.save(out / f"{path.stem}.xlsx")
        elif path.suffix == ".csv":
            shutil.copyfile(path, out / path.name)
        elif path.suffix == ".md" and path.stem in WORD:
            doc = Document()
            for text in paragraphs(path):
                doc.add_paragraph(text)
            doc.save(out / f"{path.stem}.docx")
        elif path.suffix == ".md":
            lines = [line for text in paragraphs(path) for line in [*textwrap.wrap(text, 92), ""]]
            pdf(out / f"{path.stem}.pdf", [lines[i:i + 48] for i in range(0, len(lines), 48)])
    return out


if __name__ == "__main__":
    print(f"Wrote {len(list(build().iterdir()))} files to sample/documents")
