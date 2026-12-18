# RegDesk

A private drafting tool for compliance teams. It drafts a risk memo, a supervisory checklist or a WSP addendum about a firm's use of AI, and lists the sources each draft was given, by file and page. Everything runs on one machine.

The case study is at [regdesk.org](https://regdesk.org/case-study/). `tests/test_claims.py` checks what it says, claim by claim.

**Drafts only. Not legal advice. A qualified person must review everything.**

## Set up (Python 3.12)

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/download_embedding.py      # once: the small search model, about 90 MB
pip install -r requirements-model.txt     # for local drafting with Mistral
```

Put the Mistral file at `models/mistral-7b-instruct-v0.1.Q5_K_M.gguf`. Without it, RegDesk returns the filled-in template.

Copy `config/clients.example.yaml` to `config/clients.local.yaml` and `config/access.example.yaml` to `config/access.local.yaml`, then fill in your own. Create `.env`:

```
REGDESK_LOCAL_USER=you@example.com
REGDESK_API_TOKEN=a-long-random-value
```

## Use

```bash
python ingest_documents.py                        # load files from documents/
python gradio_ui.py                               # web screen at http://127.0.0.1:7860
uvicorn api.app:app --host 127.0.0.1 --port 8000  # job API
```

| API request | What it does |
|---|---|
| `POST /v1/jobs` | Start a draft: `memo`, `checklist` or `wsp` |
| `GET /v1/jobs/{id}` | Check on it |
| `GET /v1/jobs/{id}/artifact` | Download the ZIP: draft, sources and routing record |
| `POST /v1/jobs/{id}/finalize` | File a reviewed draft |

## Keeping clients private

- **Client names and files never go in this repository.** Git ignores the client list, documents, search stores and drafts.
- `scripts/check_names.py` blocks an upload if a real client name appears in any file, in the history or in a commit message. The list of names is kept outside the project. Turn it on in each copy with `git config core.hooksPath .githooks`.
- Each client has a separate store. A search opens one client's store and the shared library, nothing else.
- Anyone not on the access list is refused. Behind Cloudflare Access, RegDesk checks the signed token and ignores plain email headers.
- Usage reporting in the libraries is off. A test fails if anything tries to reach the internet.

## Finalizing

The draft and its provenance record are copied to `archive/`, hashed with SHA-256 and readable only by the owner. Set `REGDESK_LOCK_FINALIZED=true` to lock them against edits too. The owner can still remove that lock, so this isn't a records system. The firm's own system has to keep the official copy.

## Using a hosted model

Off by default. A firm that has approved a service can set `REGDESK_LLM_PROVIDER=hosted`, `REGDESK_HOSTED_URL`, `REGDESK_HOSTED_MODEL` and `REGDESK_HOSTED_KEY`. **Client passages are then sent to that service.**

## Limits

- Listed sources are the passages the model was given. Nothing yet checks that each statement is supported by the passage it cites.
- Word files have no fixed pages, so their citations say so. Scanned PDFs need text recognition first.
- Jobs live in memory and are lost on restart. The files stay.
- There is no evaluation set yet.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

They use made-up firms and a stand-in model, so they need no downloads.
