"""The local web screen. Consultants can work on any client and ask questions. Client users can only
make documents for their own firm."""
from __future__ import annotations

import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import gradio as gr
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from loguru import logger

from access import Person, Refused, identify
from drafts import source_line, write_word
from rag_backend import KINDS, generate
from settings import settings

# Gradio's page asks for fonts and a script from other sites. The policy below blocks them, and
# local_only() removes the tags so the browser doesn't even connect.
POLICY = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws: wss:; "
          "media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; form-action 'self'")
OUTSIDE = re.compile(r"""<link\b[^>]*https?://[^>]*>|<script\b[^>]*src=["']https?://[^>]*>\s*</script>""", re.I)
PLAIN = gr.themes.Default(font=["system-ui", "sans-serif"], font_mono=["ui-monospace", "monospace"])

REFUSED = "You don't have access. Ask the RegDesk administrator."
NO_QUESTIONS = "Questions are for consultants. Please use the document buttons."


def person(request) -> Person:
    return identify(getattr(request, "headers", None))


def note(role: str, content: str) -> dict:
    return {"role": role, "content": content}


def remember(who: Person, client_id: str, question: str, answer: str) -> None:
    entry = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "email": who.email,
             "client_id": client_id, "question": question, "answer": answer}
    with settings.history_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    settings.history_file.chmod(0o600)


def recall(who: Person, client_id: str) -> list[dict]:
    """Earlier questions by this person about this client. Nobody sees anyone else's."""
    if not who.can_ask or not settings.history_file.exists():
        return []
    messages = []
    for line in settings.history_file.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry["email"] == who.email and entry["client_id"] == client_id:
            messages += [note("user", entry["question"]), note("assistant", entry["answer"])]
    return messages


def start(request: gr.Request):
    """What a person sees first. The client list holds only the clients they may open."""
    try:
        who = person(request)
    except Refused:
        return gr.update(choices=[], value=None), [note("assistant", REFUSED)]
    first = who.clients[0] if who.clients else None
    return gr.update(choices=list(who.clients), value=first), recall(who, first)


def change_client(client_id: str, request: gr.Request):
    try:
        who = person(request)
        return recall(who, who.open(client_id))
    except Refused:
        return [note("assistant", REFUSED)]


def ask(messages: list, question: str, client_id: str, request: gr.Request):
    messages = list(messages or [])
    try:
        who = person(request)
        client_id = who.open(client_id)
    except Refused:
        return [*messages, note("assistant", REFUSED)], ""
    if not who.can_ask:
        return [*messages, note("assistant", NO_QUESTIONS)], ""
    if not question.strip():
        return messages, ""
    result = generate("qa", client_id, question)
    sources = "\n".join(source_line(s) for s in result.sources) or "None found."
    answer = f"{result.text}\n\nSources:\n{sources}"
    remember(who, client_id, question, answer)
    return [*messages, note("user", question), note("assistant", answer)], ""


def make(kind: str, messages: list, client_id: str, request: gr.Request):
    messages = list(messages or [])
    try:
        client_id = person(request).open(client_id)
    except Refused:
        return [*messages, note("assistant", REFUSED)], None
    try:
        result = generate(kind, client_id)
        path = write_word(result, Path(tempfile.mkdtemp(prefix="regdesk-")) / f"{kind}.docx")
    except Exception:
        logger.exception("Drafting failed")
        return [*messages, note("assistant", "Drafting failed. See the server log.")], None
    sources = "\n".join(source_line(s) for s in result.sources) or "None found."
    parts = [KINDS[kind], result.summary, result.text, f"Sources:\n{sources}"]
    return [*messages, note("assistant", "\n\n".join(p for p in parts if p))], str(path)


def build() -> gr.Blocks:
    with gr.Blocks(title="RegDesk.org", analytics_enabled=False, theme=PLAIN) as demo:
        gr.Markdown("## RegDesk.org\nDrafts for review. Not legal advice.")
        client = gr.Dropdown(choices=[], label="Client")
        chat = gr.Chatbot(type="messages", label="Drafts and answers", allow_tags=False)
        question = gr.Textbox(placeholder="Ask a question (consultants only)", show_label=False)
        with gr.Row():
            buttons = {kind: gr.Button(f"Draft {label}") for kind, label in KINDS.items() if kind != "qa"}
        download = gr.File(label="Word file")

        demo.load(start, None, [client, chat])
        client.input(change_client, client, chat)
        question.submit(ask, [chat, question, client], [chat, question])
        for kind, button in buttons.items():
            def handler(messages, client_id, request: gr.Request, kind=kind):
                return make(kind, messages, client_id, request)
            button.click(handler, [chat, client], [chat, download])
    return demo


def web_app() -> FastAPI:
    """The screen, with every outside link removed and blocked."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            page = b"".join([part async for part in response.body_iterator]).decode()
            headers = {k: v for k, v in response.headers.items() if k != "content-length"}
            response = HTMLResponse(OUTSIDE.sub("", page), response.status_code, headers)
        response.headers["content-security-policy"] = POLICY
        response.headers["referrer-policy"] = "no-referrer"
        return response

    @app.get("/favicon.ico")
    def icon():
        return FileResponse(Path(__file__).parent / "favicon.ico")

    return gr.mount_gradio_app(app, build(), path="", show_api=False)


if __name__ == "__main__":
    uvicorn.run(web_app(), host="127.0.0.1", port=7860, log_level="warning")
