#!/usr/bin/env bash
# Provision the Foundry layer WITHOUT azd (same infra/main.bicep), then write .env.
# Preferred: `azd up` (see azure.yaml). Use this only where azd is not available.
# Usage: scripts/deploy_azure.sh <subscription-id> <environment-name> [region] [extra-model-name]
#   e.g. scripts/deploy_azure.sh 0000-... lbrecon-pov eastus2
set -euo pipefail
SUB="${1:?subscription id}"; ENVNAME="${2:?environment name, e.g. lbrecon-pov}"; LOC="${3:-eastus2}"; EXTRA="${4:-}"
cd "$(dirname "$0")/.."
az account set --subscription "$SUB"
echo "Tenant:       $(az account show --query tenantId -o tsv)"
echo "Subscription: $(az account show --query name -o tsv)"
ME=$(az ad signed-in-user show --query id -o tsv)
OUT=$(az deployment sub create -l "$LOC" -n "lbrecon-$ENVNAME" --template-file infra/main.bicep \
  --parameters environmentName="$ENVNAME" location="$LOC" principalId="$ME" extraModelName="$EXTRA" \
  --query properties.outputs -o json)
val() { echo "$OUT" | python3 -c "import json,sys;print(json.load(sys.stdin)['$1']['value'])"; }
[ -f .env ] && cp .env .env.bak
cat > .env <<ENV
LLM_PROVIDER=foundry
AZURE_AI_PROJECT_ENDPOINT=$(val AZURE_AI_PROJECT_ENDPOINT)
AZURE_AI_MODEL_DEPLOYMENT=$(val AZURE_AI_MODEL_DEPLOYMENT)
TRIAGE_MODEL_DEPLOYMENT=$(val TRIAGE_MODEL_DEPLOYMENT)
APPLICATIONINSIGHTS_CONNECTION_STRING=$(val APPLICATIONINSIGHTS_CONNECTION_STRING)
FOUNDRY_LOCAL_ENDPOINT=
FOUNDRY_LOCAL_MODEL=phi-4-mini
OLLAMA_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL=llama3.1
ENV
echo "Wrote .env (resource group: $(val AZURE_RESOURCE_GROUP)). Role assignments can take a few minutes. Next: make foundry-check"
