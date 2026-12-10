"""Chat client for direct triage, summaries and aggregate AI review.

These callers use OpenAI-compatible chat endpoints. The separate versioned
Agent Service runner does not use this chat client.

    LLM_PROVIDER=foundry        -> Foundry project in your Azure tenant (Entra ID auth, no keys)
    LLM_PROVIDER=foundry_local  -> an already-running compatible Foundry Local endpoint
    LLM_PROVIDER=ollama         -> an already-running Ollama endpoint

Locality depends on the endpoint, not the provider label. Loopback is accepted;
trusted-host exceptions require independent same-device verification.
Settings are validated by foundry/settings.py (pydantic-settings); see .env.example.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlparse

LOCAL_PROVIDERS = {"foundry_local", "ollama"}
log = logging.getLogger(__name__)


def is_local_endpoint(endpoint: str, trusted_hosts: tuple[str, ...] = ()) -> bool:
    """Locality is an endpoint boundary, never merely a provider label."""
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        return False
    if host == "localhost" or host in {h.lower() for h in trusted_hosts}:
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass
class LLM:
    client: Any
    model: str
    provider: str
    trusted_local_hosts: tuple[str, ...] = ()
    _temperature_supported: bool = field(default=True, init=False)

    @property
    def is_local(self) -> bool:
        return self.provider in LOCAL_PROVIDERS and is_local_endpoint(
            str(getattr(self.client, "base_url", "")), self.trusted_local_hosts
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = 0,
        max_completion_tokens: int | None = None,
    ) -> str:
        from openai import BadRequestError

        kw: dict[str, Any] = {"model": self.model, "messages": messages}
        if temperature is not None and self._temperature_supported:
            kw["temperature"] = temperature
        if json_mode:
            kw["response_format"] = {"type": "json_object"}
        if max_completion_tokens is not None:
            kw["max_completion_tokens"] = max_completion_tokens
        try:
            resp = self.client.chat.completions.create(**kw)
        except BadRequestError as e:  # some reasoning models / router targets reject temperature
            if "temperature" in str(e).lower() and "temperature" in kw:
                self._temperature_supported = False
                log.warning("Deployment rejected temperature; omitting it for this client session.")
                kw.pop("temperature")
                resp = self.client.chat.completions.create(**kw)
            else:
                raise
        if not resp.choices or resp.choices[0].finish_reason != "stop":
            raise RuntimeError(
                "Model response was incomplete or refused; no advisory result produced."
            )
        if getattr(resp.choices[0].message, "refusal", None):
            raise RuntimeError("Model refused the request; no advisory result produced.")
        text = resp.choices[0].message.content
        if not text or not text.strip():
            raise RuntimeError("Model returned no content; no advisory result produced.")
        return text


def get_llm(provider: str | None = None, model: str | None = None) -> LLM:
    """Build a chat client from validated settings (environment or ``.env``)."""
    from foundry.settings import FoundrySettings

    cfg = FoundrySettings()
    prov = (provider or cfg.llm_provider).lower()

    if prov == "foundry":
        from azure.ai.projects import AIProjectClient
        from azure.identity import AzureCliCredential, DefaultAzureCredential

        if cfg.azure_ai_project_endpoint is None:
            raise SystemExit(
                "Set AZURE_AI_PROJECT_ENDPOINT (see .env.example) or choose a local provider."
            )
        project = AIProjectClient(
            endpoint=str(cfg.azure_ai_project_endpoint),
            credential=(
                AzureCliCredential(tenant_id=cfg.azure_cli_tenant_id, process_timeout=60)
                if cfg.azure_cli_tenant_id
                else DefaultAzureCredential()
            ),
        )
        return LLM(
            project.get_openai_client(timeout=120, max_retries=5),
            model or cfg.triage_model_deployment or cfg.azure_ai_model_deployment,
            prov,
        )

    from openai import OpenAI

    if prov == "foundry_local":
        alias = model or cfg.foundry_local_model
        if not cfg.foundry_local_endpoint:
            raise SystemExit(
                "Set FOUNDRY_LOCAL_ENDPOINT to an already-running OpenAI-compatible Foundry Local endpoint "
                "and FOUNDRY_LOCAL_MODEL to its served model ID. SDK 2.5 uses native sessions; the legacy "
                "FoundryLocalManager(alias) API is not supported. No model is downloaded or started automatically."
            )
        if not is_local_endpoint(str(cfg.foundry_local_endpoint), cfg.trusted_local_hosts):
            raise SystemExit(
                "Foundry Local endpoint must be loopback or an explicitly approved TRUSTED_LOCAL_HOSTS host."
            )
        return LLM(
            OpenAI(
                base_url=str(cfg.foundry_local_endpoint),
                api_key="not-needed",
                timeout=120,
                max_retries=1,
            ),
            alias,
            prov,
            cfg.trusted_local_hosts,
        )

    if prov == "ollama":
        if not is_local_endpoint(str(cfg.ollama_base_url), cfg.trusted_local_hosts):
            raise SystemExit(
                "Ollama endpoint must be loopback or an explicitly approved TRUSTED_LOCAL_HOSTS host."
            )
        return LLM(
            OpenAI(base_url=str(cfg.ollama_base_url), api_key="ollama", timeout=120, max_retries=1),
            model or cfg.ollama_model,
            prov,
            cfg.trusted_local_hosts,
        )

    raise SystemExit(f"Unknown LLM_PROVIDER '{prov}'. Use foundry, foundry_local or ollama.")
