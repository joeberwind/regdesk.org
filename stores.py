"""One vector store per client, plus one shared store. Saving and searching both use this file, so
they can't disagree about where documents are kept."""
from __future__ import annotations

from functools import lru_cache

from chromadb.config import Settings as ChromaSettings
from langchain_chroma import Chroma
from langchain_core.documents import Document

from clients import GLOBAL, require_client
from settings import settings

CLIENT_COLLECTION = "regdesk_client"
GLOBAL_COLLECTION = "regdesk_global"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
PER_STORE = 8


@lru_cache(maxsize=1)
def embedding():
    from langchain_huggingface import HuggingFaceEmbeddings

    return HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)


def open_store(owner: str) -> Chroma:
    """Open a store by client id, or the shared one by "global_context"."""
    shared = owner == GLOBAL
    if not shared:
        require_client(owner)
    return Chroma(
        collection_name=GLOBAL_COLLECTION if shared else CLIENT_COLLECTION,
        persist_directory=str(settings.vectorstore_dir / owner),
        client_settings=ChromaSettings(anonymized_telemetry=False, is_persistent=True),
        embedding_function=embedding())


def count(owner: str) -> int:
    return len(open_store(owner).get(include=[])["ids"])


def retrieve(client_id: str, question: str, per_store: int = PER_STORE) -> list[Document]:
    """Passages from this client's store and the shared store, taken in turn. No other store is opened."""
    require_client(client_id)
    found = []
    for owner in (client_id, GLOBAL):
        store = open_store(owner)
        found.append(store.max_marginal_relevance_search(
            question, k=per_store, fetch_k=40, lambda_mult=0.5) if count(owner) else [])
    mixed = []
    for i in range(per_store):
        mixed += [docs[i] for docs in found if i < len(docs)]
    return mixed
