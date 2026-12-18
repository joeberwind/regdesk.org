"""Find passages, write a draft, and list the exact sources the draft was given."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.documents import Document

from citations import Statement, mark, summary
from clients import GLOBAL, require_client
from providers.llm_provider import CONTEXT_TOKENS, OUTPUT_TOKENS, get_model
from stores import retrieve

PROMPTS = Path(__file__).parent / "prompt_templates"
KINDS = {"memo": "Risk memo", "checklist": "Supervisory checklist", "wsp": "WSP addendum", "qa": "Answer"}
CHARS_PER_TOKEN = 3  # cautious: English is closer to 4
NO_MODEL = "[No model was available. This is the filled-in template, not a draft.]"
NO_PASSAGES = "No relevant documents were found."


@dataclass
class Result:
    kind: str
    client_id: str
    text: str
    model: str
    passages: list[Document] = field(default_factory=list)
    statements: list[Statement] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return summary(self.statements)

    @property
    def sources(self) -> list[dict]:
        """One entry per numbered passage, so [3] in the text means the third entry here."""
        return [{"number": n, "file": d.metadata["source"], "place": d.metadata["place"],
                 "shared": d.metadata["owner"] != self.client_id, "text": d.page_content}
                for n, d in enumerate(self.passages, 1)]


def fit(passages: list[Document], template: str, question: str) -> list[Document]:
    """Keep whole passages until the space runs out, so every listed source was really used."""
    space = (CONTEXT_TOKENS - OUTPUT_TOKENS) * CHARS_PER_TOKEN - len(template) - len(question)
    kept = []
    for passage in passages:
        space -= len(passage.page_content) + 120
        if space < 0:
            break
        kept.append(passage)
    return kept


def evidence(client_id: str, passages: list[Document]) -> list[str]:
    """What the checker compares a draft with. A firm's own documents don't always repeat its name."""
    own = client_id.replace("_", " ").replace("-", " ")
    return [f"{'' if d.metadata['owner'] == GLOBAL else own} {d.metadata['source']}. {d.page_content}"
            for d in passages]


def generate(kind: str, client_id: str, question: str = "") -> Result:
    if kind not in KINDS:
        raise ValueError("unknown document type")
    require_client(client_id)
    template = (PROMPTS / f"{kind}_prompt.txt").read_text(encoding="utf-8")
    question = question.strip() or f"Draft the {KINDS[kind]} described above."
    search = question if kind == "qa" else f"{KINDS[kind]} artificial intelligence supervision records {question}"
    passages = fit(retrieve(client_id, search), template, question)
    context = "\n\n".join(
        f"[{n}] ({d.metadata['source']}, {d.metadata['place']})\n{d.page_content}"
        for n, d in enumerate(passages, 1)) or NO_PASSAGES
    prompt = template.replace("{context}", context).replace("{question}", question)
    model = get_model()
    if model is None:
        return Result(kind, client_id, f"{NO_MODEL}\n\n{prompt}", "none", passages)
    text, statements = mark(model.write(prompt), evidence(client_id, passages))
    return Result(kind, client_id, text, model.name, passages, statements)
