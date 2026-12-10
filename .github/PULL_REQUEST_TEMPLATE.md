## What changed

## Checks
- [ ] `make validate` passes (lint, format, pyright strict, tests with coverage, security tests, rules check, neutrality scan)
- [ ] No customer data, user ids or secrets added (`config/rules.local.yaml`, `data/`, `output/` stay git-ignored)
- [ ] Report columns still match the project specification (`0_Spec_Check` all PASS)
- [ ] If a rule changed: `rule_version` bumped in `config/rules.yaml` and documented in `docs/rules.md`
- [ ] No personal attribution, customer identifiers, engagement notes, or private fingerprints added
