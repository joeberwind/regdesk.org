"""Each group checks something the RegDesk case study says."""
import json
import re
import stat
import time
import zipfile
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from docx import Document
from fastapi.testclient import TestClient

import access
import drafts
import gradio_ui
from access import Refused, identify
from api import jobs
from api.app import app
from clients import GLOBAL, require_client
from ingest_documents import ingest
from providers import llm_provider
from rag_backend import NO_MODEL, generate
from settings import settings
from stores import CLIENT_COLLECTION, GLOBAL_COLLECTION, count, open_store, retrieve


def text_of(path):
    return "\n".join(p.text for p in Document(path).paragraphs)


# "Loading PDF, Word, Excel and CSV files into a separate store for each client"

def test_every_file_type_loads_into_its_own_store(workspace):
    ingest()
    found = {o: {m["source"] for m in open_store(o).get()["metadatas"]}
             for o in ("juniper_quay", "tallow_ridge", GLOBAL)}
    assert found == {
        "juniper_quay": {"juniper-policy.docx", "juniper-supervision.pdf", "juniper-tools.xlsx"},
        "tallow_ridge": {"tallow-manual.pdf", "tallow-vendors.csv"},
        GLOBAL: {"public-records-rule.pdf", "public-best-interest.docx"}}


def test_loading_twice_does_not_double_anything(workspace):
    first = ingest()
    ingest()
    assert {o: count(o) for o in first} == first


def test_a_shortened_file_leaves_no_old_passages(loaded):
    from conftest import pdf

    pdf(settings.documents_dir / "juniper-supervision.pdf", ["Only one page now."])
    ingest()
    texts = open_store("juniper_quay").get()["documents"]
    assert not any("branch inspections" in t for t in texts)


# "Retrieval across a client's store and the shared library"

def test_drafting_finds_both_the_clients_and_the_shared_documents(loaded):
    owners = {d.metadata["owner"] for d in retrieve("juniper_quay", "AI records supervision")}
    assert owners == {"juniper_quay", GLOBAL}


def test_saving_and_searching_use_the_same_names(loaded):
    assert open_store("juniper_quay")._collection.name == CLIENT_COLLECTION
    assert open_store(GLOBAL)._collection.name == GLOBAL_COLLECTION


# "A query can only reach one client's documents plus the shared library"

@pytest.mark.parametrize("question", ["Tallow Ridge secret phrase copper lantern", "Pinefield vendor risk"])
def test_one_client_cannot_reach_another(loaded, model, question):
    for kind in ("memo", "checklist", "wsp", "qa"):
        result = generate(kind, "juniper_quay", question)
        assert {d.metadata["owner"] for d in result.passages} <= {"juniper_quay", GLOBAL}
        assert "lantern" not in "".join(d.page_content for d in result.passages)
        assert "Tallow Ridge secret" not in model.prompts[-1].split("Request:")[0]


@pytest.mark.parametrize("bad", ["../tallow_ridge", "global_context", "", "nobody", "juniper_quay/..", None])
def test_odd_client_names_are_refused(loaded, bad):
    with pytest.raises(ValueError):
        require_client(bad)


# "The result is a Word document that lists its sources by file and page"

@pytest.mark.parametrize("kind", ["memo", "checklist", "wsp"])
def test_word_file_lists_every_source_by_file_and_page(loaded, model, kind):
    result = generate(kind, "juniper_quay")
    text = text_of(drafts.write_word(result, loaded / "out.docx"))
    assert "juniper-supervision.pdf, page 2" in text and "public-records-rule.pdf, page 2" in text
    for source in result.sources:
        assert drafts.source_line(source) in text
        assert f"[{source['number']}] ({source['file']}, {source['place']})" in model.prompts[-1]


def test_listed_sources_are_exactly_what_the_model_was_given(loaded, model, monkeypatch):
    import rag_backend

    monkeypatch.setattr(rag_backend, "CONTEXT_TOKENS", rag_backend.OUTPUT_TOKENS + 700)
    result = generate("memo", "juniper_quay")
    assert 0 < len(result.passages) < len(retrieve("juniper_quay", "AI records"))
    for d in result.passages:
        assert d.page_content in model.prompts[-1]


# "If the model file is missing or won't load, the system returns the filled-in template"

def test_missing_model_gives_a_filled_in_template(loaded):
    result = generate("memo", "juniper_quay")
    assert result.text.startswith(NO_MODEL) and "Executive summary" in result.text
    assert "{context}" not in result.text and "juniper-policy.docx" in result.text


# "I kept the model behind a provider switch"

def test_the_switch_can_call_a_hosted_model(loaded, monkeypatch):
    sent = {}

    def post(url, **kwargs):
        sent.update(url=url, **kwargs)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hosted draft"}}]},
                              request=httpx.Request("POST", url))

    for name, value in {"llm_provider": "hosted", "hosted_url": "https://ai.example/v1",
                        "hosted_model": "m", "hosted_key": "k"}.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(llm_provider.httpx, "post", post)
    assert generate("memo", "juniper_quay").text == "Hosted draft"
    assert sent["url"] == "https://ai.example/v1/chat/completions" and sent["json"]["temperature"] == 0


def test_nothing_is_sent_out_by_default(loaded, monkeypatch):
    monkeypatch.setattr(llm_provider.httpx, "post", lambda *a, **k: pytest.fail("sent something out"))
    generate("memo", "juniper_quay")


def test_the_whole_flow_never_reaches_the_internet(workspace, model, monkeypatch):
    import socket

    real = socket.socket.connect

    def connect(self, address):
        if self.family != socket.AF_UNIX and address[0] not in ("127.0.0.1", "::1"):
            pytest.fail(f"tried to reach {address}")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: pytest.fail(f"looked up {host}"))
    ingest()
    drafts.write_word(generate("memo", "juniper_quay"), workspace / "out.docx")
    gradio_ui.build()


# "A job API that returns a ZIP package for each draft", and the paper trail

@pytest.fixture
def client(loaded, model):
    jobs.JOBS.clear()
    return TestClient(app, client=("127.0.0.1", 50000), headers={"Authorization": "Bearer test-token"})


def finished(client, kind="memo", client_id="juniper_quay", inputs=()):
    reply = client.post("/v1/jobs", json={"job_type": kind, "client_id": client_id, "inputs": list(inputs)})
    assert reply.status_code == 200, reply.text
    job_id = reply.json()["job_id"]
    for _ in range(200):
        state = client.get(f"/v1/jobs/{job_id}").json()
        if state["status"] in ("ready", "error"):
            break
        time.sleep(0.02)
    assert state["status"] == "ready", state
    return job_id


@pytest.mark.parametrize("kind,route", [
    ("memo", "risk_memo"), ("checklist", "supervisory_checklist"), ("wsp", "wsp_addendum")])
def test_package_has_the_draft_and_how_it_was_made(client, tmp_path, kind, route):
    job_id = finished(client, kind)
    (tmp_path / "p.zip").write_bytes(client.get(f"/v1/jobs/{job_id}/artifact").content)
    with zipfile.ZipFile(tmp_path / "p.zip") as z:
        assert set(z.namelist()) == {f"{kind}.docx", "retrieval.json", "routing_decision.json"}
        record = json.loads(z.read("retrieval.json"))
    assert (record["route"], record["model"]) == (route, "stand-in")
    assert record["retrieval"]["k"] == 8 and record["sources"][0]["file"]


def test_the_request_reaches_the_model(client, model):
    finished(client, inputs=["Focus on chatbots in branch offices"])
    assert "Focus on chatbots in branch offices" in model.prompts[-1]


@pytest.mark.parametrize("headers,host,expected", [
    ({}, "127.0.0.1", 401), ({"Authorization": "Bearer devtoken"}, "127.0.0.1", 401),
    ({"Authorization": "Bearer test-token"}, "10.0.0.5", 403)])
def test_api_refuses_strangers(loaded, headers, host, expected):
    strange = TestClient(app, client=(host, 50000), headers=headers)
    assert strange.post("/v1/jobs", json={"job_type": "memo", "client_id": "juniper_quay"}).status_code == expected


def test_api_stays_shut_without_a_token(client, monkeypatch):
    monkeypatch.setattr(settings, "api_token", "")
    assert client.get("/v1/jobs/x", headers={"Authorization": "Bearer "}).status_code == 503


@pytest.mark.parametrize("bad", ["../tallow_ridge", "nobody", "global_context"])
def test_api_refuses_unknown_clients(client, bad):
    assert client.post("/v1/jobs", json={"job_type": "memo", "client_id": bad}).status_code == 404


def test_errors_do_not_leak_details(client, monkeypatch):
    def broken(*args):
        raise RuntimeError("private detail")

    monkeypatch.setattr(jobs, "generate", broken)
    job_id = client.post("/v1/jobs", json={"job_type": "memo", "client_id": "juniper_quay"}).json()["job_id"]
    for _ in range(200):
        state = client.get(f"/v1/jobs/{job_id}").json()
        if state["status"] == "error":
            break
        time.sleep(0.02)
    assert state["status"] == "error" and "private detail" not in state["message"]


# "Hashed with SHA-256, restricted to the owner and can be locked against edits"

def filed_folder():
    return next(settings.archive_dir.rglob("SHA256SUMS")).parent


def test_finalizing_hashes_and_restricts_both_files(client):
    job_id = finished(client)
    reply = client.post(f"/v1/jobs/{job_id}/finalize", json={"reviewer": "A. Reviewer"})
    assert reply.status_code == 200, reply.text
    folder, filed = filed_folder(), reply.json()
    assert filed["draft_sha256"] == drafts.sha256(folder / "draft.docx")
    assert filed["provenance_sha256"] == drafts.sha256(folder / "provenance.json")
    record = json.loads((folder / "provenance.json").read_text())
    assert record["reviewer"] == "A. Reviewer" and record["draft_sha256"] == filed["draft_sha256"]
    for path in folder.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert drafts.unchanged(folder)
    (folder / "provenance.json").write_text("{}")
    assert not drafts.unchanged(folder)


def test_a_draft_is_finalized_once(client):
    job_id = finished(client)
    body = {"reviewer": "A. Reviewer"}
    assert client.post(f"/v1/jobs/{job_id}/finalize", json=body).status_code == 200
    assert client.post(f"/v1/jobs/{job_id}/finalize", json=body).status_code == 409


def test_locked_files_cannot_be_changed(client, monkeypatch):
    monkeypatch.setattr(settings, "lock_finalized", True)
    job_id = finished(client)
    assert client.post(f"/v1/jobs/{job_id}/finalize", json={"reviewer": "R"}).json()["locked"]
    folder = filed_folder()
    try:
        for path in folder.iterdir():
            with pytest.raises(PermissionError):
                path.write_text("changed")
    finally:
        import platform
        import subprocess

        if platform.system() == "Darwin":
            subprocess.run(["chflags", "-R", "nouchg", str(folder)], check=True)


# "Two roles: consultants can work on any client, while client users see only their own firm
#  and can't use free-form Q&A"

def as_user(monkeypatch, email):
    monkeypatch.setattr(settings, "local_user", email)
    return SimpleNamespace(headers={})


def test_consultants_can_open_any_client(loaded, monkeypatch):
    who = identify(as_user(monkeypatch, "Consultant@Example.com").headers)
    assert who.can_ask and who.clients == ("juniper_quay", "tallow_ridge")


def test_client_users_get_only_their_firm(loaded, monkeypatch):
    who = identify(as_user(monkeypatch, "pat@juniperquay.example").headers)
    assert not who.can_ask and who.clients == ("juniper_quay",)
    with pytest.raises(Refused):
        who.open("tallow_ridge")


@pytest.mark.parametrize("email", [
    "", "stranger@gmail.com", "someone@unknown.example", "pat@sub.juniperquay.example",
    "x@evil.example@juniperquay.example", "consultant@example.com.evil.example"])
def test_everyone_else_is_refused(loaded, monkeypatch, email):
    with pytest.raises(Refused):
        identify(as_user(monkeypatch, email).headers)


def test_a_plain_email_header_is_not_believed(loaded):
    with pytest.raises(Refused):
        identify({"Cf-Access-Authenticated-User-Email": "consultant@example.com"})


@pytest.fixture
def cloudflare(loaded, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(settings, "access_team_domain", "team.example")
    monkeypatch.setattr(settings, "access_audience", "regdesk")
    monkeypatch.setattr(access, "_keys", lambda: SimpleNamespace(
        get_signing_key_from_jwt=lambda t: SimpleNamespace(key=key.public_key())))

    def token(signer=key, **changes):
        claims = {"email": "pat@juniperquay.example", "aud": "regdesk", "iss": "https://team.example",
                  "exp": time.time() + 60, **changes}
        return {"Cf-Access-Jwt-Assertion": jwt.encode(claims, signer, algorithm="RS256")}
    return token


def test_a_signed_token_is_believed(cloudflare):
    assert identify(cloudflare()).clients == ("juniper_quay",)


@pytest.mark.parametrize("changes", [
    {"exp": 1}, {"aud": "other"}, {"iss": "https://other.example"}, {"email": "x@gmail.com"}])
def test_bad_tokens_are_refused(cloudflare, changes):
    with pytest.raises(Refused):
        identify(cloudflare(**changes))


def test_a_forged_token_is_refused(cloudflare):
    with pytest.raises(Refused):
        identify(cloudflare(signer=rsa.generate_private_key(public_exponent=65537, key_size=2048)))


def test_the_local_user_setting_is_ignored_when_sign_in_is_on(cloudflare, monkeypatch):
    monkeypatch.setattr(settings, "local_user", "consultant@example.com")
    with pytest.raises(Refused):
        identify({})


# "The local web interface drafts them"

@pytest.mark.parametrize("kind", ["memo", "checklist", "wsp"])
def test_web_screen_drafts_each_document(loaded, model, monkeypatch, kind):
    request = as_user(monkeypatch, "pat@juniperquay.example")
    messages, path = gradio_ui.make(kind, [], "juniper_quay", request)
    assert "juniper-supervision.pdf, page 2" in messages[-1]["content"]
    assert "juniper-supervision.pdf, page 2" in text_of(path)


def test_web_screen_refuses_the_wrong_client(loaded, model, monkeypatch):
    request = as_user(monkeypatch, "pat@juniperquay.example")
    messages, path = gradio_ui.make("memo", [], "tallow_ridge", request)
    assert path is None and messages[-1]["content"] == gradio_ui.REFUSED and not model.prompts


def test_web_screen_shows_people_only_their_clients(loaded, monkeypatch):
    menu, _ = gradio_ui.start(as_user(monkeypatch, "pat@juniperquay.example"))
    assert menu["choices"] == [("juniper_quay", "juniper_quay")] or menu["choices"] == ["juniper_quay"]
    menu, messages = gradio_ui.start(as_user(monkeypatch, "stranger@gmail.com"))
    assert menu["choices"] == [] and messages[-1]["content"] == gradio_ui.REFUSED


def test_questions_are_for_consultants_and_history_is_private(loaded, model, monkeypatch):
    request = as_user(monkeypatch, "consultant@example.com")
    messages, _ = gradio_ui.ask([], "Who reviews AI output?", "juniper_quay", request)
    assert "Sources:" in messages[-1]["content"]
    assert gradio_ui.change_client("juniper_quay", request)
    assert not gradio_ui.change_client("tallow_ridge", request)
    request = as_user(monkeypatch, "pat@juniperquay.example")
    messages, _ = gradio_ui.ask([], "Who reviews AI output?", "juniper_quay", request)
    assert messages[-1]["content"] == gradio_ui.NO_QUESTIONS and len(model.prompts) == 1
    assert gradio_ui.change_client("juniper_quay", request) == []


def test_web_page_asks_other_sites_for_nothing(loaded):
    with TestClient(gradio_ui.web_app()) as browser:
        reply = browser.get("/")
        assert browser.get("/favicon.ico").status_code == 200
    assert reply.status_code == 200 and "RegDesk" in reply.text
    assert "default-src 'self'" in reply.headers["content-security-policy"]
    tags = re.findall(r"<(?:link|script|img|iframe)\b[^>]*>", reply.text)
    assert tags and not [t for t in tags if re.search(r"""(?:src|href)=["'](?:https?:)?//""", t)]
