<img src="logo.png" alt="AI Compliance Partners" width="200">

# RegDesk.org

A private drafting tool for compliance teams. It drafts a risk memo, a supervisory checklist or a WSP addendum about a firm's use of AI, and lists the sources each draft was given, by file and page. Everything runs on one machine.

The case study is at [regdesk.org](https://regdesk.org/case-study/). `tests/test_claims.py` checks what it says, claim by claim.

**Drafts only. Not legal advice. A qualified person must review everything.**

![RegDesk.org showing a draft checklist for a made-up firm, with a source number on each statement](docs/screen.jpg)

Read a [full sample draft](docs/sample-checklist.md), exactly as RegDesk wrote it.

## What it does about made-up statements

The model is told to cite every statement. It doesn't always, and sometimes it cites the wrong passage or makes something up. So RegDesk compares each statement with the passages the model was given:

| Mark | Meaning |
|---|---|
| `[2]` | The model cited passage 2, and the wording fits |
| `[2, matched]` | The model gave no source. RegDesk found that passage 2 fits closely |
| `[check source]` | The model gave a source, and the wording doesn't fit it |
| `[no source]` | Nothing fits |

This compares words, names and figures, not meaning. It can't tell "may" from "may not". It shows a reviewer where to look first.

## How well it works

`python eval/run.py` asks 22 questions and drafts 6 documents for two made-up firms, using real SEC rules. Results with Mistral 7B, December 18, 2026:

| Test | Result |
|---|---|
| Search finds the right file | 16 of 16 |
| Answer is right | 15 of 16 |
| Right file shown, by the model or by RegDesk | 15 of 16 |
| Right file cited by the model on its own | 12 of 16 |
| Says so when the documents have no answer | 4 of 6 |
| Made-up answers that were not flagged | 0 of 6 |

| Draft | Statements with a source that fits |
|---|---|
| Supervisory checklists | 14 of 15 |
| WSP addenda | 19 of 24 |
| Risk memos | 21 of 46 |

- **Risk memos are the weak spot.** The model fills them with general advice about AI that isn't in the firm's documents. Stricter instructions made it add false citations instead, so I took them out.
- **This is a small test, and I tuned the instructions and the checker on it.** Expect somewhat worse results on new documents.
- The answers are in [eval/results.json](eval/results.json), so you can judge them yourself. Each draft took between 49 and 110 seconds on an Apple M4 with 16 GB of memory.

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

## Try it with the sample firms

```bash
python sample/build.py           # writes 11 PDF, Word, Excel and CSV files
cp sample/sample.env .env
python ingest_documents.py
python gradio_ui.py
```

Juniper Quay Securities and Tallow Ridge Advisers are made up. The SEC rules are public text from [ecfr.gov](https://www.ecfr.gov).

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

- The source check compares wording, not meaning. A statement can share a passage's words and still get it wrong.
- The model sometimes says something isn't covered when it is.
- Word files have no fixed pages, so their citations say so. Scanned PDFs need text recognition first.
- Jobs live in memory and are lost on restart. The files stay.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

They use made-up firms and a stand-in model, so they need no downloads. `eval/run.py` is the one that uses the real model.

## How it was built

I set the requirements, designed the system, and reviewed and tested it. AI coding agents wrote most of the code.

## License

[MIT](LICENSE). The SEC rules in `sample/text/shared` are US government works in the public domain.
