"""Marking statements that don't point to a source."""
import pytest
from docx import Document

import drafts
from citations import CHECK_SOURCE, NO_SOURCE, mark
from rag_backend import generate

PASSAGES = [
    "A registered principal must review and approve AI output before it goes to a customer. The date is recorded.",
    "Each branch is inspected once a year. Staff tell the incident desk within 60 minutes of an exposure."]


def one(line):
    text, statements = mark(f"Risk memo\n{line}", PASSAGES)
    return text.split("\n", 1)[1], statements


@pytest.mark.parametrize("line", [
    "1. Review of AI output", "## Training", "Recommended controls:", "**Risks identified**",
    "Not covered in the documents provided."])
def test_headings_and_gaps_are_left_alone(line):
    assert one(line) == (line, [])


@pytest.mark.parametrize("line", [
    "A principal must approve AI output [1].", "A principal must approve AI output. [1]",
    "* Branches are inspected every year [2]",
    "Branches are inspected every year [2(b)].", "[2] Each branch is inspected yearly."])
def test_a_fitting_citation_is_left_alone(line):
    text, statements = one(line)
    assert text == line and statements[0].status == "cited"


def test_an_uncited_statement_is_matched_to_its_passage():
    text, statements = one("- Each branch is inspected once a year.")
    assert text == "- Each branch is inspected once a year. [2, matched]"
    assert (statements[0].status, statements[0].sources) == ("matched", (2,))


@pytest.mark.parametrize("line", [
    "The chief technology officer chairs an ethics committee.", "- Staff are trained",
    "Staff tell the incident desk within 90 minutes of an exposure."])
def test_made_up_statements_and_wrong_figures_get_no_source(line):
    text, statements = one(line)
    assert text == f"{line} {NO_SOURCE}" and statements[0].status == "none"


def test_a_citation_to_the_wrong_passage_is_flagged_with_the_better_one():
    assert one("Each branch is inspected once a year [1].")[0].endswith(f"{CHECK_SOURCE} [2, matched]")


def test_a_claim_about_another_firm_is_not_supported_by_this_firms_file():
    text, _ = one("Tallow Ridge Advisers inspects each branch once a year [2].")
    assert text.endswith(CHECK_SOURCE)


def test_a_number_that_is_not_in_the_list_is_flagged():
    assert CHECK_SOURCE in one("Each branch is inspected once a year [9].")[0]


def test_one_citation_does_not_cover_the_next_sentence():
    _, statements = one("Branches are inspected every year [2]. The board meets on Tuesdays.")
    assert [s.status for s in statements] == ["cited", "none"]


def test_the_word_file_highlights_and_counts(loaded, model, monkeypatch):
    monkeypatch.setattr(model, "write", lambda prompt: "Memo\nThe ethics committee meets on Tuesdays.")
    result = generate("memo", "juniper_quay")
    doc = Document(drafts.write_word(result, loaded / "out.docx"))
    assert any(p.text.startswith("1 statements: 0 cited") and "1 with no source" in p.text for p in doc.paragraphs)
    assert [r.text for p in doc.paragraphs for r in p.runs if r.font.highlight_color] == [NO_SOURCE]


def test_the_sample_files_build_and_load(workspace, monkeypatch):
    import sys
    from pathlib import Path

    from ingest_documents import ingest
    from settings import settings

    root = Path(__file__).resolve().parent.parent / "sample"
    monkeypatch.syspath_prepend(str(root))
    sys.modules.pop("build", None)
    import build

    monkeypatch.setattr(settings, "documents_dir", build.build(workspace / "sample"))
    monkeypatch.setattr(settings, "clients_file", root / "clients.yaml")
    assert len(list(settings.documents_dir.iterdir())) == 11
    totals = ingest()
    assert set(totals) == {"juniper_quay", "tallow_ridge", "global_context"} and totals["global_context"] > 50
