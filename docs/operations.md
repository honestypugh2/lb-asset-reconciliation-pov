# Operating the optional providers and infrastructure

The deterministic engine and synthetic tests require no Azure resources or model
service. See the [runbook](./runbook.md) for local execution. This guide documents
the project's optional integrations, not the steps that originally created it.

## Configuration

| Setting | Purpose |
|---|---|
| `LLM_PROVIDER` | `foundry`, `foundry_local`, or `ollama`; CLI provider overrides it |
| `AZURE_AI_PROJECT_ENDPOINT` | Approved Foundry project endpoint |
| `AZURE_CLI_TENANT_ID` | Optional local CLI tenant pin; selects `AzureCliCredential` instead of the default credential chain |
| `AZURE_CLI_SUBSCRIPTION_ID` | Agent hybrid only: selects the exact CLI account by subscription; takes precedence over tenant pin without changing global defaults |
| `AZURE_AI_MODEL_DEPLOYMENT` / `TRIAGE_MODEL_DEPLOYMENT` | Existing served cloud deployment IDs |
| `FOUNDRY_LOCAL_ENDPOINT` / `FOUNDRY_LOCAL_MODEL` | Already-running OpenAI-compatible local endpoint and served model |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | Already-running Ollama endpoint and model |
| `TRUSTED_LOCAL_HOSTS` | Explicitly verified same-device host exceptions for local inference |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Required metadata-only tracing for Agent Service hybrid; optional status-only logging for aggregate AI review |

Keep configuration private. Local settings are read from `.env`. The azd
postprovision hook writes separate ignored `.env.azure` with restrictive permissions
and fails if required deployment outputs are missing. It preserves existing `.env`.
Load cloud settings explicitly using `uv run --env-file .env.azure ...`; dotenv
files are not shell scripts.

For multi-tenant workstations, set `AZURE_CLI_TENANT_ID` to the approved resource
tenant in private cloud configuration. This avoids following an unrelated active
CLI subscription and does not change global Azure sign-in state. The CLI must
already be signed in to that tenant. Leave it unset when managed/workload identity
or another `DefaultAzureCredential` source is intended.

Local models are not downloaded or started by this project. Configure a supported
endpoint and verify the served model ID before running triage. Windows/WSL
connectivity must preserve the same-device boundary. See
[model component contracts](../foundry/README.md) for limitations.

## Infrastructure contract

[azure.yaml](../azure.yaml) uses subscription-scope [Bicep](../infra/main.bicep).
It provisions:

| Component | Implementation |
|---|---|
| Resource group and deployment outputs | [main.bicep](../infra/main.bicep) |
| Foundry account, project and model deployments | [foundry.bicep](../infra/modules/foundry.bicep) |
| Log Analytics and Application Insights | [monitoring.bicep](../infra/modules/monitoring.bicep) |
| Account-scoped Foundry User access | [roles.bicep](../infra/modules/roles.bicep) |

No engine hosting, source-system connector, model download, GPU VM or automatic
telemetry ingestion is included. API versions are control-plane contracts, not
model/service release pins. Model availability and quota must be checked against
the live catalog before an authorized deployment.

Select an azd environment with an explicitly approved subscription and region.
Review `DEPLOY_MODEL_ROUTER`, `DEPLOY_CHAT_MODEL`, `CHAT_MODEL_NAME`,
`CHAT_MODEL_VERSION`, `CHAT_MODEL_CAPACITY`, `EXTRA_MODEL_NAME`, and
`CONNECT_APPINSIGHTS` before provisioning. Template defaults are not permission
to deploy additional models. Check the deployment preview for unwanted resources.
Keep environment-specific plans and deployment outcomes in ignored `.azure/`,
not this documentation.

## Authorization and cost

Obtain separate authorization for:

1. Infrastructure creation/change and spending.
2. Model inference, including synthetic tests.
3. Customer aggregate or pseudonymized row transfer.
4. Telemetry emission and retention.
5. Resource deletion/purge.

GlobalStandard model usage is pay-as-you-go; monitoring ingestion and other usage
can incur charges. No guaranteed zero-cost deployment or enforced spending cap is
provided by the project. A local endpoint also needs an approved execution device.

## Validation without inference

```bash
make validate
make test-modes
uv run --env-file .env.azure python -m scripts.check_env --provider foundry --skip-model
```

The last command checks tooling and configuration, not model quality or complete
RBAC correctness. Verify resource/model provisioning states and actual
resource-scoped roles separately. An authenticated Projects
`deployments.list()` request can check metadata access without inference.
Do not treat a GET on a bare project URL or an unsupported models-list route as
a model-health check.

Preflight returns nonzero for missing prerequisites, invalid configuration,
unavailable CLI sign-in or a failed model check. Python 3.12+ is required.
`--skip-model` never invokes a model and cannot establish endpoint availability.
Local-provider checks do not require Azure tooling or sign-in.

## Authorized provider runs

Follow the [runbook's hybrid commands](./runbook.md#hybrid-and-provider-comparison).
Keep the same run, row selection, evidence and prompt when comparing providers.
Use explicit model IDs and distinct tags for additional model comparisons.

Cloud triage requires `ALLOW_ROW_DATA=1`; aggregate review requires
`ALLOW_CLOUD=1`. Neither flag represents authorization by itself.
Managed saved-agent evaluation separately requires `--allow-cloud` (or
`ALLOW_EVAL_CLOUD=1` with `make agent-eval`); local evaluation does not send data.
It scores already-saved decisions, not a new inference run. See the
[evaluation modes](./solution-patterns.md#policy-agent-foundry-hybrid-and-evaluations)
for local, managed, explicit fallback and combined behavior.
The direct-model baseline does not initialize tracing. The separately versioned
[Agent Service hybrid](./hybrid-agent.md) requires Application Insights configuration
and exports metadata-only traces by default. Aggregate-review telemetry remains
opt-in. Automatic prompt/row logging is not supported.
Custom telemetry ingestion is not verification of the native Foundry trace-tree
experience; follow the [single tracing contract](./hybrid-agent.md#tracing-and-performance).

## Troubleshooting and retirement

- Missing local endpoint/model: configure an already-running compatible service;
  do not assume the Python SDK starts it.
- Authorization error: verify Entra sign-in, project endpoint and Foundry User
  scope; allow role propagation time.
- Missing/unsupported model: inspect the approved deployment's exact model ID,
  version and SKU; failures are surfaced rather than treated as valid reviews.
- Account operation conflict: project/model/connection operations are serialized
  by Bicep; inspect deployment operations before retrying.
- Reference differences: compare inputs, effective rules and options before
  accepting a new baseline.
- Before deletion, verify the selected azd environment, complete resource list
  and explicit purge authorization. Never infer cleanup approval from test completion.
- Retain/delete exports, reports and model outputs only under approved handling
  and retention rules. Ignore rules are not access controls.
