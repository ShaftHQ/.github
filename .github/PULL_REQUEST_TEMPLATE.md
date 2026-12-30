## Summary

Describe the change concisely, what problem it solves, and what stays out of scope.

## Linked Issue

- Closes #<issue-number>

> **Non-Closing-Verb Hygiene:** Never place GitHub closing verbs (`Closes`, `Fixes`, `Resolves`, etc.) adjacent to non-closing or parent tracker issue references (even when negated). Reference non-closing trackers as `Related to owner/repo#<number>` and verify GraphQL `closingIssuesReferences` after opening the PR.

## Caliber v2.1 & Brand Contract Checklist

- [ ] **Obsidian-First & Color Partition:** Obsidian-First `#0F172A` maintained; strict **SHAFT Engine** color partition (`0% #C4162A` and `0% #526378` in `shaft-lockup-*.svg` and SHAFT badges/CSS); zero 33-hex legacy leaks (including `#E11D48`)
- [ ] **Zero-CLS Dual-Theme Media:** All `#gh-light-mode-only` / `#gh-dark-mode-only` and `<picture>` lockups and hero assets declare explicit positive integer `width`/`height` matching intrinsic aspect ratios, paired light/dark variants, and `data-geometry="caliber-v1"`
- [ ] **Typography & Naming:** Verified **Caliber Duo** (`4 WOFF2 + 4 TTF`) SHA-256 digests and Space-Separated Title Case product names (`SHAFT Engine`, `Automatest`, `Chaos Engine`, `Chaos Terminal`, `Chaos Control`, `Chaos Cut`, `Chaos VR`, `Chaos Hub`)

## Anti-Contract-Theater & Real E2E Verification

- [ ] Real end-to-end validator/CLI execution test added or updated (not mock-only or assertion-free contract theater)
- [ ] Existing tests were NOT weakened, skipped, or deleted to make CI pass
- [ ] Negative/failure-path fixtures verified with deterministic non-zero exit codes

## Checks & Proof

Paste exact local/CI verification commands run and their observed results:

```text
python3 -m unittest discover -s .github/scripts -v
python3 .github/scripts/check_brand_assets.py
python3 .github/scripts/check_governance.py
```

## Security & Hygiene

- [ ] No secrets, tokens, credentials, client/employer material, or local private paths included
- [ ] Any GitHub Actions `uses:` references added/modified are pinned to full 40-character lowercase commit SHAs on Node 24
- [ ] Non-closing-verb hygiene verified (`closingIssuesReferences` matches only intended closing issues)
- [ ] Independent adversarial review completed before merge
