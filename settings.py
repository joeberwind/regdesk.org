"""Settings, read from environment variables or a private .env file. Every one has a safe default."""
import os
from pathlib import Path

# Several libraries report usage or check for updates by default. Nothing here may call out, so this
# runs before any of them load. scripts/download_embedding.py is the one exception, run by hand.
for name, value in {"ANONYMIZED_TELEMETRY": "False", "GRADIO_ANALYTICS_ENABLED": "False",
                    "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1",
                    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}.items():
    os.environ.setdefault(name, value)

from pydantic_settings import BaseSettings, SettingsConfigDict  # noqa: E402


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REGDESK_", env_file=".env", extra="ignore")

    # Where things are kept. None of these folders belong in git.
    documents_dir: Path = Path("documents")
    vectorstore_dir: Path = Path("vectorstore")
    deliverables_dir: Path = Path("deliverables")
    archive_dir: Path = Path("archive")
    history_file: Path = Path("history.jsonl")
    clients_file: Path = Path("config/clients.local.yaml")
    access_file: Path = Path("config/access.local.yaml")

    # The model. "local" keeps everything on this machine.
    llm_provider: str = "local"
    model_path: Path = Path("models/mistral-7b-instruct-v0.1.Q5_K_M.gguf")
    hosted_url: str = ""
    hosted_model: str = ""
    hosted_key: str = ""

    # Sign-in. Without these, nobody but local_user gets in.
    access_team_domain: str = ""
    access_audience: str = ""
    local_user: str = ""
    api_token: str = ""

    # Finalized drafts
    org_name: str = "RegDesk"
    lock_finalized: bool = False


settings = Settings()
