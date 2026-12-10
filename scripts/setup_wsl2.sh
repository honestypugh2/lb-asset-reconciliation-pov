#!/usr/bin/env bash
# One-time WSL2 (Ubuntu 22.04/24.04) setup for this repo. Safe to re-run.
# Run from the repo root inside WSL:  bash scripts/setup_wsl2.sh
set -euo pipefail
echo "== System packages"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git unzip curl ca-certificates make

if ! command -v az >/dev/null; then
  echo "== Azure CLI"; curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash
fi
az bicep install >/dev/null 2>&1 || az bicep upgrade >/dev/null 2>&1 || true

if ! command -v azd >/dev/null; then
  echo "== Azure Developer CLI"; curl -fsSL https://aka.ms/install-azd.sh | bash
fi

if ! command -v uv >/dev/null; then
  echo "== uv (Python package manager)"; curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "== Python environment (uv creates .venv from pyproject.toml / uv.lock)"
uv python install 3.12
if [ -f uv.lock ]; then uv sync --frozen --all-extras --group dev; else uv lock && uv sync --all-extras --group dev; fi
uv run pre-commit install || true

mkdir -p data/raw data/truth output
chmod +x scripts/*.sh
echo
echo "Done. Next:"
echo "  1) az login --tenant <your-tenant-id>      (add --use-device-code if no browser opens)"
echo "  2) bash scripts/deploy_azure.sh <subscription-id> rg-lbrecon-pov eastus2"
echo "  3) cp config/rules.local.example.yaml config/rules.local.yaml  (only if the zip did not include it), then: uv run python scripts/check_env.py"
echo "  4) make validate        (lint, format, pyright strict, tests + coverage, security tests, scans)"
