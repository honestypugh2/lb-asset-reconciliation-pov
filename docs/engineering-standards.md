# Engineering standards

These are maintainer-facing contracts for the existing product, not scaffolding
prompts or repository creation history. For user workflows, start with the
[documentation index](./README.md).

## Environment and quality gates

Use Python 3.12 for development. Dependency ranges and tool settings are defined in
[pyproject.toml](../pyproject.toml).

```bash
make lock                         # create uv.lock if it is absent
make setup                        # uv sync --frozen --all-extras --group dev
make validate                     # required before committing
```

Commit the lockfile when establishing or updating the dependency baseline.
`make upgrade` resolves newer versions within the declared ranges.

### Agent Framework security hold

Follow Microsoft's [repository update](https://devblogs.microsoft.com/agent-framework/microsoft-agent-framework-repository-update/).
The Python meta-package is pinned to `agent-framework==1.26.0` in both dependency
declarations. Do not relax this pin or accept an automated upgrade until Microsoft
provides further guidance. Exact required sub-packages are an alternative when
deliberately reducing the optional integration set.

Versions `1.26.1` and `1.26.2` were unauthorized, credential-stealing releases.
Removal from PyPI does not remove cached or previously installed copies. Check
lockfiles, installed metadata, CI/build logs, images, mirrors, proxies, and caches
for historical exposure. The current installed version alone cannot prove that
an environment was never affected.

If either affected version was installed, treat the environment as compromised:
rotate accessible credentials, rebuild from a clean image rather than downgrading
in place, remove affected cached artifacts, and review cloud/CI audit logs.
Follow [PYSEC-2026-4388](https://osv.dev/vulnerability/PYSEC-2026-4388) for indicators
and remediation details. Python startup itself executes the malicious code;
do not start Python in an environment suspected of containing it.

| Gate | Command | Scope |
|---|---|---|
| Lint | `make lint` | Ruff |
| Formatting | `make format-check` | Ruff format check |
| Types | `make typecheck` | Strict engine checks; standard checks for optional layers and tests |
| Tests | `make test` | Synthetic tests with branch coverage; minimum coverage 85 percent |
| Security invariants | `make test-security` | Read-only engine, data isolation, guarded model outputs |
| Rules | `make check-config` | Base rules plus any local overlay |
| Sharing checks | `make secret-scan` | Data files, customer email addresses, local user ids, secrets, ignore rules |
| Dependencies | `make dependency-scan` | pip-audit |
| SBOM | `make sbom` | CycloneDX output in ignored `artifacts/` |

`make format` changes formatting and applies Ruff fixes. Review those changes before committing.
CI uses read-only repository permissions and actions pinned by commit SHA.
The Python matrix explicitly sets `UV_PYTHON` so the repository's development
interpreter pin does not make different matrix jobs test the same interpreter.
Devcontainer and editor setup tasks use the frozen lockfile, like `make setup`.
The generated `uv.lock` is exempt only from the large-file hook's 500 KiB limit;
it remains committed and subject to the other applicable checks.

## Structure and contracts

The package uses a `src/` layout and exposes `lbrecon` as its console command.
Keep the engine deterministic and network-free. Optional model integrations belong
in `foundry/`; review workflow code belongs in `workflows/`.

[contracts.py](../src/lbrecon/contracts.py) defines pydantic models whose aliases
are the export headers. Missing required columns stop the run. Row-level validation
issues are reported in `DQ_Input_Contract` without changing source values.

[spec.py](../src/lbrecon/spec.py) fixes report field names and ordering.
Contract tests enforce these fields and the `0_Spec_Check` gate.

## Configuration and documentation

- Committed configuration contains generic rules and placeholder examples only.
- Private user ids and assignment rules belong in ignored `config/rules.local.yaml`.
- Secrets and deployment settings belong in ignored `.env`/`.env.azure`; azd state is also private.
- Tests use synthetic records from [builders.py](../tests/builders.py).
- Rule changes require a `rule_version` update and corresponding [rules documentation](./rules.md).
- `docs/` contains project documentation, not delivery plans, correspondence, customer
  results, or personal attribution. Keep engagement notes in ignored `engagement-notes/`.
- Reference fingerprints are private artifacts under ignored `expected/`.
- Local authoring prompts, agent configuration and generation transcripts are
  excluded from the shareable project. Use ignored `project-authoring/` or local
  tool configuration; preserve product usage and contributor documentation.
