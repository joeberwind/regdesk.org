# api/router.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

CONFIG_PATH = Path("config/routing_policy.yaml")


class RouteDecision(BaseModel):
    route_id: str
    prompt_template: str | None = None
    retrieval: dict[str, Any] = {}
    reflection: dict[str, Any] = {}
    model_params: dict[str, Any] = {}
    packaging: dict[str, Any] = {}
    output_schema: str | None = None
    audit: dict[str, Any] = {}


@dataclass
class RoutingPolicy:
    raw: dict[str, Any]

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> RoutingPolicy:
        with path.open("r") as f:
            raw = yaml.safe_load(f)
        return cls(raw=raw)

    def _match_intent(self, text: str, route: dict[str, Any]) -> bool:
        intent = route.get("intent", {})
        req_any: list[str] = [s.lower() for s in intent.get("required_any", [])]
        if not req_any:
            return False
        t = text.lower()
        return any(kw in t for kw in req_any)

    def decide(
        self,
        requested_task: str,
        client_slug: str | None = None,
        explicit_route_id: str | None = None,
    ) -> RouteDecision:
        defaults = self.raw.get("defaults", {})
        routes = self.raw.get("routes", [])
        chosen = None

        if explicit_route_id:
            chosen = next((r for r in routes if r.get("id") == explicit_route_id), None)
        else:
            for r in routes:
                if self._match_intent(requested_task, r):
                    chosen = r
                    break

        if not chosen:
            # fallback
            chosen = next(r for r in routes if r.get("id") == "risk_memo")

        model_params = {
            "model": chosen.get("model", defaults.get("model")),
            "max_input_tokens": chosen.get("max_input_tokens", defaults.get("max_input_tokens")),
            "max_output_tokens": chosen.get("max_output_tokens", defaults.get("max_output_tokens")),
            "temperature": chosen.get("temperature", defaults.get("temperature")),
            "top_p": chosen.get("top_p", defaults.get("top_p")),
            "cost_cap_usd": chosen.get("cost_cap_usd", defaults.get("cost_cap_usd")),
            "latency_cap_ms": chosen.get("latency_cap_ms", defaults.get("latency_cap_ms")),
        }

        retrieval = {**defaults.get("retrieval", {}), **(chosen.get("retrieval") or {})}
        packaging = {**defaults.get("packaging", {}), **(chosen.get("packaging") or {})}
        reflection = defaults.get("reflection", {}).copy()
        if "reflection" in chosen:
            reflection.update(chosen["reflection"])

        decision = RouteDecision(
            route_id=chosen["id"],
            prompt_template=chosen.get("prompt_template"),
            retrieval=retrieval,
            reflection=reflection,
            model_params=model_params,
            packaging=packaging,
            output_schema=chosen.get("output_schema"),
            audit={
                "client_slug": client_slug,
                "requested_task": requested_task,
                "routing_source": "explicit" if explicit_route_id else "intent",
            },
        )
        return decision


def save_routing_decision(decision: RouteDecision, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "routing_decision.json"
    p.write_text(decision.model_dump_json(indent=2))
    return p
