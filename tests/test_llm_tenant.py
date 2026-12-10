"""Explicit local tenant selection must not follow unrelated CLI defaults."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import HttpUrl


@pytest.mark.parametrize("tenant", ["00000000-0000-0000-0000-000000000001", None])
def test_cloud_client_uses_explicit_cli_tenant_or_default_chain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tenant: str | None
) -> None:
    import azure.ai.projects
    import azure.identity
    from foundry.llm import get_llm
    from foundry.settings import FoundrySettings

    monkeypatch.chdir(tmp_path)
    settings = FoundrySettings(
        azure_ai_project_endpoint=HttpUrl("https://synthetic.example/api/projects/test"),
        azure_cli_tenant_id=tenant,
    )
    monkeypatch.setattr("foundry.settings.FoundrySettings", lambda: settings)
    selected: list[str | None] = []
    credential = object()

    def cli(*, tenant_id: str, process_timeout: int) -> object:
        assert process_timeout > 0
        selected.append(tenant_id)
        return credential

    def default() -> object:
        selected.append(None)
        return credential

    def project(**kwargs: object) -> SimpleNamespace:
        assert kwargs["credential"] is credential
        return SimpleNamespace(get_openai_client=lambda **_: object())

    monkeypatch.setattr(azure.identity, "AzureCliCredential", cli)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", default)
    monkeypatch.setattr(azure.ai.projects, "AIProjectClient", project)
    get_llm("foundry")
    assert selected == [tenant]
