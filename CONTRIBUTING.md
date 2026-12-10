# Contributing

1. `make setup` (first time only: `make lock` to create `uv.lock`, then commit it).
2. `uv run pre-commit install`.
3. Make the change with a synthetic test (`tests/builders.py`). Mark it `unit`, `contract` or `security`.
4. `make validate` must pass. Coverage must stay at or above 85 percent.
5. Rule changes: bump `rule_version` in `config/rules.yaml` and update [rules documentation](./docs/rules.md).
6. Keep personal names, customer identifiers, and engagement material out of shareable files.
   Use generic synthetic test identifiers. Put private notes in ignored `engagement-notes/`
   and private reference fingerprints in ignored `expected/`.
