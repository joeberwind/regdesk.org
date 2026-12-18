"""The model switch. "local" runs Mistral on this machine. "hosted" calls a service the firm chose."""
from __future__ import annotations

from functools import lru_cache

import httpx
from loguru import logger

from settings import settings

CONTEXT_TOKENS = 8192
OUTPUT_TOKENS = 3000


class HostedModel:
    """Any service that accepts OpenAI-style chat requests. Off unless the firm turns it on."""

    def __init__(self, url: str, model: str, key: str):
        self.url, self.name, self._key = url.rstrip("/"), model, key

    def write(self, prompt: str) -> str:
        reply = httpx.post(
            f"{self.url}/chat/completions", timeout=300,
            headers={"Authorization": f"Bearer {self._key}"},
            json={"model": self.name, "temperature": 0, "max_tokens": OUTPUT_TOKENS,
                  "messages": [{"role": "user", "content": prompt}]})
        reply.raise_for_status()
        return reply.json()["choices"][0]["message"]["content"].strip()


class LocalModel:
    def __init__(self):
        from langchain_community.llms import LlamaCpp

        self.name = settings.model_path.name
        self._llm = LlamaCpp(model_path=str(settings.model_path), n_ctx=CONTEXT_TOKENS, n_batch=512,
                             n_gpu_layers=-1, max_tokens=OUTPUT_TOKENS, temperature=0.0, seed=0, verbose=False)

    def write(self, prompt: str) -> str:
        return self._llm.invoke(f"[INST] {prompt} [/INST]").strip()


@lru_cache(maxsize=1)
def get_model():
    """The chosen model, or None if it can't be used. Callers then return the filled-in template."""
    if settings.llm_provider == "hosted":
        if not (settings.hosted_url and settings.hosted_model):
            raise RuntimeError("hosted model chosen, but REGDESK_HOSTED_URL or REGDESK_HOSTED_MODEL is missing")
        return HostedModel(settings.hosted_url, settings.hosted_model, settings.hosted_key)
    if settings.llm_provider != "local":
        raise RuntimeError("REGDESK_LLM_PROVIDER must be local or hosted")
    if not settings.model_path.exists():
        logger.warning("The local model file is missing, so drafts will be filled-in templates")
        return None
    try:
        return LocalModel()
    except Exception as error:
        logger.error("The local model would not load ({}), so drafts will be templates", type(error).__name__)
        return None
