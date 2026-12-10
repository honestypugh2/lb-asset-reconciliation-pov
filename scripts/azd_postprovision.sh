#!/bin/sh
# Write cloud outputs separately; never replace private local-provider configuration.
set -eu
cd "$(dirname "$0")/.."
get() {
  v="$(azd env get-value "$1")" || return 1
  [ -n "$v" ] || { echo "Missing required deployment output: $1" >&2; return 1; }
  printf '%s' "$v"
}
endpoint="$(get AZURE_AI_PROJECT_ENDPOINT)"
model="$(get AZURE_AI_MODEL_DEPLOYMENT)"
triage="$(get TRIAGE_MODEL_DEPLOYMENT)"
monitor="$(get APPLICATIONINSIGHTS_CONNECTION_STRING)"
umask 077
cat > .env.azure <<ENV
# Written by azd postprovision ($(date -u +%Y-%m-%dT%H:%M:%SZ)). Re-run: azd provision
LLM_PROVIDER=foundry
AZURE_AI_PROJECT_ENDPOINT=$endpoint
AZURE_AI_MODEL_DEPLOYMENT=$model
TRIAGE_MODEL_DEPLOYMENT=$triage
APPLICATIONINSIGHTS_CONNECTION_STRING=$monitor
ENV
echo "Wrote private .env.azure; existing .env is unchanged. Load cloud outputs explicitly when testing."
echo "Role assignments can take a few minutes to apply. Next: make foundry-check"
