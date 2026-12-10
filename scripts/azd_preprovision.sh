#!/bin/sh
# azd preprovision hook: make sure the role assignment has a principal (azd usually sets this itself).
set -eu
current="$(azd env get-value AZURE_PRINCIPAL_ID 2>/dev/null || true)"
case "$current" in
  ""|*ERROR*)
    if command -v az >/dev/null 2>&1; then
      id="$(az ad signed-in-user show --query id -o tsv)"
      azd env set AZURE_PRINCIPAL_ID "$id"
      echo "Set AZURE_PRINCIPAL_ID for the Foundry User role assignment."
    else
      echo "AZURE_PRINCIPAL_ID not set and Azure CLI not found; cannot provision verified access." >&2
      exit 1
    fi
    ;;
esac
