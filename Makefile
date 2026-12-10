# `make validate` is the quality gate.
RUN_ID ?= POV-$(shell date +%Y-%m-%d)
DATA ?= data/raw
PROVIDER ?= foundry
MODEL ?=
TAG ?= $(PROVIDER)
ROWS ?= 50
ALLOW_ROW_DATA ?= 0
ALLOW_CLOUD ?= 0
TRUTH ?=
CLOUD_ENV ?= .env.azure
AGENT_VERSION ?=
BATCH_SIZE ?= 10
REQUEST_INTERVAL ?= 30
EVAL_MODE ?= local
ALLOW_EVAL_CLOUD ?= 0

.PHONY: setup lock upgrade lint format format-check typecheck test test-security test-contract \
	check-config run run-12wk dependency-scan secret-scan sbom bicep validate clean \
	foundry-deploy foundry-check foundry-summary foundry-triage foundry-eval workflow-demo \
	stage reproduce verify checks checks-only diff azd-up azd-provision azd-down foundry-deploy-az \
	review-edition ai-review compare-llm benchmark triage-ollama triage-foundry-local \
	triage-foundry hybrid-review test-modes reproduce-v3 synthetic-run hybrid-agent agent-eval

setup:
	uv sync --frozen --all-extras --group dev
lock:
	uv lock
upgrade:
	uv lock --upgrade
lint:
	uv run ruff check .
format:
	uv run ruff format .
	uv run ruff check --fix .
format-check:
	uv run ruff format --check .
typecheck:
	uv run pyright
	uv run pyright -p pyrightconfig.extras.json
test:
	uv run pytest --cov --cov-report=term-missing --cov-report=xml
test-security:
	uv run pytest -m security
test-contract:
	uv run pytest -m contract
check-config:
	uv run lbrecon --check-config
run:
	uv run lbrecon --data $(DATA) --out output --run-id $(RUN_ID)
run-12wk:
	uv run lbrecon --data $(DATA) --out output --run-id $(RUN_ID) --compact

# ---- Reproduce a private reference workbook (see docs/reproducibility.md) ----
ZIPS ?=
EXPECTED ?= expected/reference.json
stage:
	uv run python scripts/stage_zips.py $(ZIPS)
reproduce:
	uv run lbrecon --data $(DATA) --out output --run-id $(RUN_ID)
	uv run python scripts/verify_run.py output/$(RUN_ID) --expected $(EXPECTED)
# Generic compatibility alias; requires an approved private reference fingerprint.
reproduce-v3: reproduce
verify:
	uv run python scripts/verify_run.py output/$(RUN_ID) --expected $(EXPECTED)

# ---- Reuse for other historical checks (see docs/reuse.md) ----
CHECKS ?= config/checks/examples.yaml
OLD ?=
NEW ?=
checks:
	uv run lbrecon --data $(DATA) --out output --run-id $(RUN_ID) --checks $(CHECKS)
checks-only:
	uv run lbrecon --data $(DATA) --out output --run-id CHECKS-$(RUN_ID) --checks $(CHECKS) --checks-only
diff:
	uv run python scripts/diff_runs.py output/$(OLD) output/$(NEW)
dependency-scan:
	uv run pip-audit --skip-editable
secret-scan:
	uv run python scripts/scan_public.py
sbom:
	mkdir -p artifacts
	uv export --frozen --all-extras --all-groups --format cyclonedx1.5 --output-file artifacts/sbom.cdx.json > /dev/null
bicep:
	az bicep build --file infra/main.bicep --stdout > /dev/null
validate: lint format-check typecheck test test-security check-config secret-scan
clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml artifacts

# ---- Optional Microsoft Foundry layer (assists only; the engine above decides every flag) ----
# Provision with azd (azure.yaml + infra/): resource group, monitoring, Foundry resource + project,
# model deployments and your Foundry User role. `azd down --purge` removes all of it.
azd-up:
	azd up
azd-provision:
	azd provision
azd-down:
	azd down --purge --force
foundry-deploy: azd-provision
SUB ?=
ENV ?= lbrecon-pov
LOC ?= eastus2
foundry-deploy-az:
	bash scripts/deploy_azure.sh $(SUB) $(ENV) $(LOC)
foundry-check:
	uv run python -m scripts.check_env
foundry-summary:
	uv run python -m foundry.summarize --manifest-dir output/$(RUN_ID)
foundry-triage:
	uv run python -m foundry.triage --run-dir output/$(RUN_ID) --provider $(PROVIDER) --tag $(TAG) --max-rows $(ROWS) $(if $(MODEL),--model $(MODEL),) $(if $(filter 1,$(ALLOW_ROW_DATA)),--allow-row-data,)
foundry-eval:
	uv run python -m foundry.evaluate --run-dir output/$(RUN_ID) --truth data/truth/known_answers.csv
agent-eval:
	uv run python -m foundry.evaluate_agent --run-dir output/$(RUN_ID) --tag $(TAG) --truth "$(TRUTH)" --mode $(EVAL_MODE) $(if $(filter 1,$(ALLOW_EVAL_CLOUD)),--allow-cloud,)
workflow-demo:
	uv run python -m workflows.review_workflow --run-dir output/$(RUN_ID) --max-rows 5
hybrid-review:
	uv run python -m workflows.review_workflow --run-dir output/$(RUN_ID) --triage-tag $(TAG) --max-rows $(ROWS)
triage-ollama:
	$(MAKE) foundry-triage PROVIDER=ollama TAG=ollama
triage-foundry-local:
	$(MAKE) foundry-triage PROVIDER=foundry_local TAG=foundry_local
triage-foundry:
	uv run --env-file $(CLOUD_ENV) $(MAKE) foundry-triage PROVIDER=foundry TAG=foundry
hybrid-agent:
	uv run --env-file $(CLOUD_ENV) python -m foundry.agent_hybrid --run-dir output/$(RUN_ID) --tag $(TAG) --agent-version "$(AGENT_VERSION)" --max-rows $(ROWS) --batch-size $(BATCH_SIZE) --request-interval $(REQUEST_INTERVAL) $(if $(filter 1,$(ALLOW_ROW_DATA)),--allow-row-data,)
review-edition:
	uv run python -m lbrecon.review_edition output/$(RUN_ID)
ai-review:
	uv run python -m foundry.ai_review --run-dir output/$(RUN_ID) --provider $(PROVIDER) --tag $(TAG) $(if $(MODEL),--model $(MODEL),) $(if $(filter 1,$(ALLOW_CLOUD)),--allow-cloud,)
compare-llm:
	uv run python -m foundry.compare_providers --run-dir output/$(RUN_ID) $(if $(TRUTH),--truth $(TRUTH),)
test-modes:
	uv run pytest tests/test_modes.py tests/test_foundry_layer.py tests/test_llm_tenant.py tests/test_agent_hybrid.py tests/test_workflow.py tests/test_ai_review.py tests/test_checks.py
benchmark:
	uv run python scripts/benchmark.py
synthetic-run:
	uv run python scripts/benchmark.py --rows 10 --snapshots 3 --keep-run output/$(RUN_ID)
