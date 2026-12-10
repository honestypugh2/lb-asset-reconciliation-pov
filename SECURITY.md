# Security

- **Read-only by design.** The engine reads exported CSV files only. It has no ServiceNow, SentinelOne or
  network client (enforced by `tests/test_security.py`), and every run manifest records
  `writes_to_source_systems: false`.
- **No customer data in source control.** `data/`, `output/`, `config/*.local.yaml` and `.env` are
  git-ignored; `scripts/scan_public.py` (pre-commit and CI) fails on data files, customer e-mail addresses,
  user ids from the local overlay, or secrets.
- **Shareable project files only.** Personal names and customer identifiers do not belong in code,
  metadata, examples, or documentation. Keep engagement notes in ignored `engagement-notes/`,
  reference fingerprints in ignored `expected/`, and azd state in ignored `.azure/`.
  Ignore rules do not protect files included in a manually created archive.
  Local agent instructions and project-generation records belong in ignored
  authoring paths, not shareable documentation. The sharing scanner rejects these
  paths if Git includes them despite ignore rules.
  Customer HTML review artifacts under `data/` are private too, even when user names were replaced
  with aliases: serials and device names can still identify customer inventory.
- **Identity, not keys.** Optional Foundry calls use Microsoft Entra ID (`DefaultAzureCredential`).
  No API keys are stored in code or configuration.
- **AI is advisory.** Model output is validated (pydantic) and guarded: unknown actions, invented users or
  malformed output fall back to `SEND_TO_REVIEWER`. People approve every change.
- **Supply chain.** `uv.lock` pins every dependency, `make dependency-scan` runs pip-audit, `make sbom`
  writes a CycloneDX SBOM, and CI actions are pinned by commit SHA.

Report a concern to the repository owner. Do not include customer data in the report.
