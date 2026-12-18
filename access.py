"""Who is asking, and what they may see. Anyone not recognized is refused."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import jwt
import yaml
from loguru import logger

from clients import client_ids, require_client
from settings import settings


class Refused(Exception):
    pass


@dataclass(frozen=True)
class Person:
    email: str
    role: str  # "consultant" or "client"
    clients: tuple[str, ...]

    @property
    def can_ask(self) -> bool:
        return self.role == "consultant"

    def open(self, client_id: str | None) -> str:
        """The client this person may work on. A client user always gets their own firm or a refusal."""
        wanted = client_id or (self.clients[0] if len(self.clients) == 1 else None)
        if wanted not in self.clients:
            raise Refused("no access to that client")
        return require_client(wanted)


@lru_cache(maxsize=1)
def _keys() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"https://{settings.access_team_domain}/cdn-cgi/access/certs")


def signed_in_email(headers) -> str:
    """The email Cloudflare Access signed for. Without Access, only REGDESK_LOCAL_USER is used.

    A plain email header is never trusted, because anyone can send one."""
    if settings.access_team_domain:
        if not settings.access_audience:
            raise Refused("sign-in is not set up")
        token = next((v for k, v in dict(headers or {}).items()
                      if k.lower() == "cf-access-jwt-assertion"), None)
        if not token:
            raise Refused("not signed in")
        try:
            claims = jwt.decode(
                token, _keys().get_signing_key_from_jwt(token).key, algorithms=["RS256"],
                audience=settings.access_audience, issuer=f"https://{settings.access_team_domain}",
                options={"require": ["exp", "aud", "iss", "email"]})
        except jwt.PyJWTError as error:
            logger.warning("Sign-in refused: {}", type(error).__name__)
            raise Refused("not signed in") from None
        return claims["email"].strip().lower()
    if settings.local_user:
        return settings.local_user.strip().lower()
    raise Refused("not signed in")


def identify(headers) -> Person:
    email = signed_in_email(headers)
    if not settings.access_file.exists():
        raise Refused("no access list")
    listed = yaml.safe_load(settings.access_file.read_text(encoding="utf-8")) or {}
    if email in {str(e).strip().lower() for e in listed.get("consultants") or []}:
        return Person(email, "consultant", tuple(client_ids()))
    domains = {str(d).strip().lower(): c for d, c in (listed.get("client_domains") or {}).items()}
    client = domains.get(email.rpartition("@")[2]) if email.count("@") == 1 else None
    if client in client_ids():
        return Person(email, "client", (client,))
    raise Refused("not on the access list")
