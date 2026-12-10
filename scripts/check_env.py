"""Pre-flight check: tools, Azure sign-in, .env values and one tiny model call (no customer data).

python -m scripts.check_env [--provider foundry|foundry_local|ollama] [--skip-model]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]


def ok(msg: str) -> None:
    print(f"  [ok]   {msg}")


def bad(msg: str) -> None:
    print(f"  [fix]  {msg}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=("foundry", "foundry_local", "ollama"))
    ap.add_argument("--skip-model", action="store_true")
    a = ap.parse_args(argv)
    failures: list[str] = []

    def fail(message: str) -> None:
        failures.append(message)
        bad(message)

    try:
        from foundry.settings import FoundrySettings

        cfg = FoundrySettings()
    except (ImportError, OSError, ValidationError) as exc:
        fail(f"Provider settings could not be loaded ({type(exc).__name__}).")
        return 1
    prov = a.provider or cfg.llm_provider
    print("Tools")
    tools = ("python3", "git", "az", "azd") if prov == "foundry" else ("python3", "git")
    for t in tools:
        found = shutil.which(t)
        (ok if found else fail)(f"{t} {'found' if found else 'missing (see docs/operations.md)'}")
    ok(f"Python {sys.version.split()[0]}") if sys.version_info >= (3, 12) else fail(
        "Python 3.12+ required"
    )
    if str(ROOT).startswith("/mnt/"):
        print("  [note] Repo is on /mnt/; a Linux filesystem is recommended for WSL performance.")
    else:
        ok("Repo is not under /mnt/.")
    if prov == "foundry":
        print("Azure")
        az = shutil.which("az")
        if az is not None:
            command = [az, "account", "show"]
            if cfg.azure_cli_subscription_id:
                command += ["--subscription", cfg.azure_cli_subscription_id]
            try:
                acct = subprocess.run(  # noqa: S603 - resolved executable and fixed arguments
                    command,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if acct.returncode == 0:
                    ok("Azure CLI account is available; this is not a resource-access check.")
                else:
                    fail("Azure CLI account unavailable; sign in to the approved account.")
            except (OSError, subprocess.TimeoutExpired) as exc:
                fail(f"Azure CLI not usable ({type(exc).__name__}).")
    print(f"Model provider: {prov}")
    if prov == "foundry":
        ep = str(cfg.azure_ai_project_endpoint or "")
        if ep.startswith("https://") and "<" not in ep:
            ok("AZURE_AI_PROJECT_ENDPOINT is configured.")
        else:
            fail("Set an approved HTTPS AZURE_AI_PROJECT_ENDPOINT.")
    else:
        from foundry.llm import is_local_endpoint

        endpoint = cfg.foundry_local_endpoint if prov == "foundry_local" else cfg.ollama_base_url
        if endpoint and is_local_endpoint(str(endpoint), cfg.trusted_local_hosts):
            ok(
                "A device-local compatible endpoint is configured; availability is not yet verified."
            )
        else:
            fail("Configure a loopback or explicitly approved device-local endpoint.")
    if failures:
        return 1
    if a.skip_model:
        ok("Configuration checks passed; model invocation was skipped.")
        return 0
    try:
        from azure.core.exceptions import AzureError
        from openai import APIError
    except ImportError:
        fail("Optional model dependencies are missing; run make setup.")
        return 1

    try:
        from foundry.llm import get_llm

        llm = get_llm(prov)
        reply = llm.chat([{"role": "user", "content": "Reply with the single word: ready"}])
        ok(f"{llm.provider}/{llm.model} replied: {reply.strip()[:40]}")
    except (
        ImportError,
        OSError,
        ValueError,
        RuntimeError,
        APIError,
        AzureError,
        SystemExit,
    ) as exc:
        fail(f"Model check failed ({type(exc).__name__}); no successful readiness result.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
