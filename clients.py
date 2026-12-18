"""The private list of clients and their files. It is never committed: see config/clients.example.yaml."""
from __future__ import annotations

import re

import yaml

from settings import settings

GLOBAL = "global_context"
VALID = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*")


def load_files() -> dict[str, str]:
    """File name -> client id, or "global_context" for public material shared by everyone."""
    if not settings.clients_file.exists():
        return {}
    data = yaml.safe_load(settings.clients_file.read_text(encoding="utf-8")) or {}
    for name, client in data.items():
        if not isinstance(client, str) or not VALID.fullmatch(client):
            raise ValueError(f"not a valid client id for {name!r}")
    return data


def client_ids() -> list[str]:
    return sorted({c for c in load_files().values() if c != GLOBAL})


def require_client(client_id: str) -> str:
    """Return the id if it is a real client. Anything else, including a path, is refused."""
    if not isinstance(client_id, str) or not VALID.fullmatch(client_id) or client_id not in client_ids():
        raise ValueError("unknown client")
    return client_id
