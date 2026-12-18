"""Run once, by hand: download the small search model (about 90 MB) so RegDesk can work offline."""
import os

os.environ["HF_HUB_OFFLINE"] = "0"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

from huggingface_hub import snapshot_download  # noqa: E402

print(snapshot_download("sentence-transformers/all-MiniLM-L6-v2",
                        allow_patterns=["*.json", "*.txt", "model.safetensors", "1_Pooling/*"]))
