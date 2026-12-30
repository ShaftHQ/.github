# Optional Owner-Applied Ruleset Template (`#15`)

> **Not applied automatically.** Live `main` branch protection / rulesets are intentionally left untouched for repository owners to enable when desired.

## Check Name Mapping

- **Workflow:** `Brand Assets Contract` (`.github/workflows/brand-assets.yml`)
- **UI display label:** `Brand Assets Contract / verify-brand-assets`
- **Ruleset API `context`:** `verify-brand-assets` (`integration_id: 15368` — GitHub Actions)

## Apply (Owner Action)

```bash
gh api --method POST repos/ShaftHQ/.github/rulesets \
  --input .github/rulesets/main-brand-assets.json
```

Verify after applying:

```bash
gh api repos/ShaftHQ/.github/rulesets
```

## Remove / Disable

```bash
gh api --method DELETE repos/ShaftHQ/.github/rulesets/<ruleset-id>
```
