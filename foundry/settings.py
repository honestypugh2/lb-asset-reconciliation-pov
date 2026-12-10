"""Environment settings for the optional Foundry layer, validated with pydantic-settings.

Values come from environment variables or a local ``.env`` file (never committed). See ``.env.example``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["foundry", "foundry_local", "ollama"]


class FoundrySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_provider: Provider = "foundry_local"
    azure_ai_project_endpoint: HttpUrl | None = None
    azure_cli_tenant_id: str | None = Field(
        default=None,
        description="Explicit Azure CLI tenant for local runs; unset uses DefaultAzureCredential",
    )
    azure_cli_subscription_id: str | None = Field(
        default=None,
        description="Agent hybrid: select the exact CLI account by subscription instead of tenant",
    )
    azure_ai_model_deployment: str = "model-router"
    triage_model_deployment: str | None = Field(
        default=None, description="e.g. your Microsoft-Decision-1.1 deployment"
    )
    foundry_local_endpoint: HttpUrl | None = None
    foundry_local_model: str = "phi-4-mini"
    trusted_local_hosts: tuple[str, ...] = Field(
        default=(),
        description="Explicitly approved device-local hosts, e.g. a Windows host used from WSL",
    )
    ollama_base_url: HttpUrl = HttpUrl("http://localhost:11434/v1")
    ollama_model: str = "llama3.1"
    applicationinsights_connection_string: str | None = None

    @field_validator(
        "azure_ai_project_endpoint",
        "azure_cli_tenant_id",
        "azure_cli_subscription_id",
        "foundry_local_endpoint",
        "triage_model_deployment",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, v: Any) -> Any:
        """An empty value in .env means "not set"."""
        return None if isinstance(v, str) and not v.strip() else v
