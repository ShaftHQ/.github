#!/usr/bin/env python3
"""Unit and adversarial negative-path tests for .github/scripts/check_governance.py."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent / "check_governance.py"
REPO_ROOT = SCRIPT_PATH.parents[2]

spec = importlib.util.spec_from_file_location("check_governance", SCRIPT_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class GovernanceCheckTest(unittest.TestCase):
    @contextlib.contextmanager
    def _temp_repo(self):
        td = Path(tempfile.mkdtemp(prefix="shafthq-gov-test-"))
        try:
            root = td / "repo"
            root.mkdir()
            for rel in (
                "SECURITY.md",
                "SUPPORT.md",
                "CODE_OF_CONDUCT.md",
                ".github/dependabot.yml",
                ".github/PULL_REQUEST_TEMPLATE.md",
                ".github/ISSUE_TEMPLATE/config.yml",
                ".github/ISSUE_TEMPLATE/legacy_redirect.yml",
                ".github/rulesets/main-brand-assets.json",
                ".github/workflows/brand-assets.yml",
                ".github/workflows/live-link-probe.yml",
            ):
                src = REPO_ROOT / rel
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            yield root
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_live_repo_passes(self) -> None:
        self.assertEqual(mod.check_repo(REPO_ROOT), [])

    def test_allows_name_or_with_before_uses_and_ignores_block_scalar_uses(self) -> None:
        wf = """name: Test
on: [push]
permissions:
  contents: read
jobs:
    verify-brand-assets:
        runs-on: ubuntu-latest
        timeout-minutes: 5
        steps:
            - name: Checkout repo
              with:
                  persist-credentials: false
              uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1, node24
            - name: Echo example
              run: |
                  echo "uses: actions/setup-python@v5"
"""
        contexts, errs = mod._parse_workflow(wf, "test.yml")
        self.assertEqual(errs, [])
        self.assertEqual(contexts, {"verify-brand-assets"})

    def test_rejects_flow_style_unpinned_and_deprecated_pins(self) -> None:
        wf = """name: FlowBypass
on: [push]
permissions:
  contents: read
jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps: [{ uses: "actions/setup-python@v5" }]
"""
        _, errs = mod._parse_workflow(wf, "flow.yml")
        self.assertTrue(any("unpinned action" in e for e in errs), errs)

        with self._temp_repo() as root:
            wf_path = root / ".github/workflows/brand-assets.yml"
            wf_path.write_text(
                wf_path.read_text(encoding="utf-8").replace(
                    "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0, node24",
                    "actions/setup-python@bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb # Node 20",
                ),
                encoding="utf-8",
            )
            errs2 = mod.check_repo(root)
            self.assertTrue(any("unapproved or non-Node24" in e for e in errs2), errs2)
            self.assertTrue(any("deprecated Node runtime" in e for e in errs2), errs2)

    def test_job_display_name_replaces_job_id_and_rejects_bad_permissions(self) -> None:
        wf = """name: Named
on: [push]
permissions: write-all
jobs:
  internal-id:
    name: Display Check
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""
        contexts, errs = mod._parse_workflow(wf, "named.yml")
        self.assertEqual(contexts, {"Display Check"})
        self.assertTrue(any("write-all" in e for e in errs), errs)
        self.assertTrue(any("timeout-minutes" in e for e in errs), errs)

    def test_rejects_ruleset_drift_and_bad_json(self) -> None:
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            for r in data["rules"]:
                if r.get("type") == "required_status_checks":
                    r["parameters"]["required_status_checks"][0]["context"] = "stale-check"
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("not found in workflow jobs" in e for e in errs), errs)

            rs.write_text("{bad json", encoding="utf-8")
            errs_bad = mod.check_repo(root)
            self.assertTrue(any("invalid JSON" in e for e in errs_bad), errs_bad)

    def test_rejects_missing_community_health_leaks_and_symlinks(self) -> None:
        with self._temp_repo() as root:
            (root / "SECURITY.md").unlink()
            (root / "CODE_OF_CONDUCT.md").unlink()
            (root / "SUPPORT.md").write_text(
                "# Support\nSee /home/alice/notes and docs.automatest.org and SECURITY.md for info.\n",
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("SECURITY.md" in e for e in errs), errs)
            self.assertTrue(any("CODE_OF_CONDUCT.md" in e for e in errs), errs)
            self.assertTrue(any("local home path" in e for e in errs), errs)

            outside = root.parent / "outside.md"
            outside.write_text("# Security\n" + "x" * 60, encoding="utf-8")
            (root / "SECURITY.md").symlink_to(outside)
            errs_sym = mod.check_repo(root)
            self.assertTrue(any("symlink" in e for e in errs_sym), errs_sym)

    def test_issue18_rejects_bad_issue_config_yaml_and_missing_redirects(self) -> None:
        # blank_issues_enabled: true rejected
        with self._temp_repo() as root:
            cfg = root / ".github/ISSUE_TEMPLATE/config.yml"
            cfg.write_text(cfg.read_text(encoding="utf-8").replace("blank_issues_enabled: false", "blank_issues_enabled: true"), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("blank_issues_enabled" in e for e in errs), errs)

        # Missing canonical redirect target URL rejected
        with self._temp_repo() as root:
            cfg = root / ".github/ISSUE_TEMPLATE/config.yml"
            cfg.write_text(
                cfg.read_text(encoding="utf-8").replace(
                    "https://github.com/ShaftHQ/shafthq.github.io/issues",
                    "https://example.com/wrong-docs",
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("shafthq.github.io/issues" in e for e in errs), errs)

        # Tab indentation and unbalanced quotes in config.yml rejected
        with self._temp_repo() as root:
            cfg = root / ".github/ISSUE_TEMPLATE/config.yml"
            cfg.write_text("blank_issues_enabled: false\ncontact_links:\n\t- name: \"unclosed\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("tab indentation" in e for e in errs), errs)

        with self._temp_repo() as root:
            cfg = root / ".github/ISSUE_TEMPLATE/config.yml"
            cfg.write_text("blank_issues_enabled: false\ncontact_links:\n  - name: \"unclosed\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("unbalanced quotes" in e for e in errs), errs)

    def test_issue18_rejects_broken_markdown_links_fences_and_closing_verbs(self) -> None:
        # Broken relative link in SUPPORT.md
        with self._temp_repo() as root:
            sp = root / "SUPPORT.md"
            sp.write_text(sp.read_text(encoding="utf-8") + "\nSee [missing](DOES_NOT_EXIST.md).\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("broken relative link" in e for e in errs), errs)

        # Disallowed http:// link in SECURITY.md
        with self._temp_repo() as root:
            sec = root / "SECURITY.md"
            sec.write_text(sec.read_text(encoding="utf-8") + "\nSee [legacy](http://example.com/vuln).\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("disallowed link scheme" in e for e in errs), errs)

        # Unclosed code fence in PULL_REQUEST_TEMPLATE.md
        with self._temp_repo() as root:
            pr = root / ".github/PULL_REQUEST_TEMPLATE.md"
            pr.write_text(pr.read_text(encoding="utf-8") + "\n```bash\necho broken\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("unclosed Markdown fenced code block" in e for e in errs), errs)

        # Closing verb adjacent to numeric issue ID in PULL_REQUEST_TEMPLATE.md
        with self._temp_repo() as root:
            pr = root / ".github/PULL_REQUEST_TEMPLATE.md"
            pr.write_text(pr.read_text(encoding="utf-8") + "\n- Do not close AutomatestHQ/chaos-engine#1454\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("closing verb adjacent to a numeric issue reference" in e for e in errs), errs)

        # Legacy PascalCase product name in CODE_OF_CONDUCT.md
        with self._temp_repo() as root:
            coc = root / "CODE_OF_CONDUCT.md"
            coc.write_text(coc.read_text(encoding="utf-8") + "\nMaintained by ChaosEngine team.\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("ChaosEngine" in e for e in errs), errs)

        # Invalid issue form field type and broken markdown link inside legacy_redirect.yml
        with self._temp_repo() as root:
            form = root / ".github/ISSUE_TEMPLATE/legacy_redirect.yml"
            form.write_text(
                form.read_text(encoding="utf-8").replace(
                    "type: dropdown",
                    "type: unsupported_widget",
                ).replace(
                    "https://github.com/ShaftHQ/.github/blob/main/SECURITY.md",
                    "MISSING_LOCAL.md",
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("unsupported_widget" in e for e in errs), errs)
            self.assertTrue(any("broken relative link" in e for e in errs), errs)

    def test_issue18_cli_e2e_deterministic_exit_codes(self) -> None:
        ok_res = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(REPO_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertIn("GOVERNANCE_PASS", ok_res.stdout)

        with self._temp_repo() as root:
            (root / ".github/PULL_REQUEST_TEMPLATE.md").unlink()
            fail_res = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--root", str(root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(fail_res.returncode, 1, fail_res.stdout)
            self.assertIn("GOVERNANCE_FAIL", fail_res.stderr)
            self.assertIn("PULL_REQUEST_TEMPLATE.md", fail_res.stderr)

    def test_adv_review_workflow_quoted_keys_flow_steps_and_job_permissions(self) -> None:
        # P1-2: quoted YAML keys cannot bypass SHA pin or persist-credentials
        wf_quoted = """name: QuotedBypass
on: [push]
permissions:
  contents: read
jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - 'uses': actions/setup-python@v5
      - "uses": actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
"""
        _, errs = mod._parse_workflow(wf_quoted, "quoted.yml")
        self.assertTrue(any("unpinned action" in e for e in errs), errs)
        self.assertTrue(any("persist-credentials: false" in e for e in errs), errs)

        # P2-9 & P2-10: Unicode digit timeout, per-step flow checkout isolation, job-level write permission
        wf_flow = """name: FlowIsolation
on: [push]
permissions:
  contents: read
jobs:
  verify:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    timeout-minutes: ²
    steps: [{ name: "persist-credentials: false", uses: "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" }]
"""
        _, errs2 = mod._parse_workflow(wf_flow, "flow2.yml")
        self.assertTrue(any("job-level permission" in e for e in errs2), errs2)
        self.assertTrue(any("timeout-minutes" in e for e in errs2), errs2)
        self.assertTrue(any("persist-credentials: false" in e for e in errs2), errs2)

    def test_adv_review_issue_templates_and_markdown_hardening(self) -> None:
        # P2-3: duplicate contact_links key in config.yml
        with self._temp_repo() as root:
            cfg = root / ".github/ISSUE_TEMPLATE/config.yml"
            cfg.write_text(
                cfg.read_text(encoding="utf-8")
                + '\ncontact_links:\n  - name: Shadow\n    url: https://example.com/shadow\n    about: Shadow\n',
                encoding="utf-8",
            )
            self.assertTrue(any("duplicate key 'contact_links'" in e for e in mod.check_repo(root)))

        # P2-4: duplicate attributes.value and 1-space block scalar indentation in form
        with self._temp_repo() as root:
            form = root / ".github/ISSUE_TEMPLATE/legacy_redirect.yml"
            form.write_text(
                form.read_text(encoding="utf-8").replace(
                    "      value: |\n",
                    "      value: |\n        [bad](NO_SUCH.md)\n      value: safe\n",
                    1,
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("duplicate attributes key 'value'" in e for e in errs), errs)

        # P2-5: substring-spoofed canonical redirect URL rejected
        with self._temp_repo() as root:
            sp = root / "SUPPORT.md"
            sp.write_text(
                sp.read_text(encoding="utf-8").replace(
                    "https://github.com/AutomatestHQ/shaft/issues",
                    "https://github.com/AutomatestHQ/shaft/issues.evil.example",
                ),
                encoding="utf-8",
            )
            self.assertTrue(any("missing exact canonical redirect link" in e for e in mod.check_repo(root)))

        # P2-6, P2-7, P2-8, P2-9: full URL closing verb, HTML entity brand bypass, backtick /home leak, IPv6 URL crash
        with self._temp_repo() as root:
            pr = root / ".github/PULL_REQUEST_TEMPLATE.md"
            pr.write_text(
                pr.read_text(encoding="utf-8")
                + "\nCloses https://github.com/AutomatestHQ/chaos-engine/issues/1454\n"
                + "Chaos&#x45;ngine\n"
                + "See `/home/alice/secret` and [ipv6](https://[bad).\n",
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("closing verb adjacent" in e for e in errs), errs)
            self.assertTrue(any("ChaosEngine" in e for e in errs), errs)
            self.assertTrue(any("local home path" in e for e in errs), errs)
            self.assertTrue(any("malformed URL" in e for e in errs), errs)

    def test_issue21_workflow_security_lint_and_dependabot_hardening(self) -> None:
        # Injected unpinned-tag fixture fails deterministically
        with self._temp_repo() as root:
            wf = root / ".github/workflows/brand-assets.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace(
                    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1, node24",
                    "actions/checkout@v4",
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("unpinned action 'actions/checkout@v4'" in e for e in errs), errs)

        # Inline, multiline block-scalar, and flow-step unsafe ${{ github.event.* }} interpolations rejected
        wf_inject = """name: InjectTest
on: [pull_request]
permissions: { contents: read }
jobs:
  lint:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo "${{ github.event.pull_request.title }}"
      - name: Multiline injection
        run: |
          echo "ok"
          echo ${{ github.event.issue.body }}
          echo ${{ github.head_ref }}
          echo ${{ inputs.target }}
      - { run: "echo ${{ github['event']['head_commit']['message'] }}" }
"""
        _, errs_inj = mod._parse_workflow(wf_inject, "inject.yml")
        self.assertEqual(len([e for e in errs_inj if "unsafe shell interpolation" in e]), 5, errs_inj)

        # Flow-style top-level permissions: { contents: read } passes; write rejected
        wf_flow_perm_write = """name: PermWrite
on: [push]
permissions: { contents: write }
jobs:
  j:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo safe
"""
        _, errs_pw = mod._parse_workflow(wf_flow_perm_write, "pw.yml")
        self.assertTrue(any("least-privilege" in e for e in errs_pw), errs_pw)

        # Missing or misconfigured .github/dependabot.yml rejected
        with self._temp_repo() as root:
            dep = root / ".github/dependabot.yml"
            dep.unlink()
            self.assertTrue(any("dependabot.yml" in e for e in mod.check_repo(root)))

            dep.write_text(
                'version: 2\nupdates:\n  - package-ecosystem: "github-actions"\n    directory: "/"\n    schedule:\n      interval: "monthly"\n',
                encoding="utf-8",
            )
            errs_dep = mod.check_repo(root)
            self.assertTrue(any("schedule.interval 'weekly'" in e for e in errs_dep), errs_dep)

    def test_issue22_ruleset_parity_merge_only_signatures_and_default_branch(self) -> None:
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["conditions"]["ref_name"]["include"] = ["refs/heads/dev"]
            data["rules"] = [
                r for r in data["rules"] if r.get("type") not in ("required_signatures", "deletion")
            ]
            for r in data["rules"]:
                if r.get("type") == "pull_request":
                    r["parameters"]["allowed_merge_methods"] = ["squash"]
                    r["parameters"]["required_review_thread_resolution"] = False
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("protect default branch" in e for e in errs), errs)
            self.assertTrue(any("allowed_merge_methods" in e for e in errs), errs)
            self.assertTrue(any("required_review_thread_resolution" in e for e in errs), errs)
            self.assertTrue(any("required_signatures" in e for e in errs), errs)
            self.assertTrue(any("deletion" in e for e in errs), errs)

    def test_adv_r1_regressions_workflow_dependabot_and_ruleset_bypasses(self) -> None:
        # Multiline plain run:, quote-aware '}}' bypass, toJSON(github), flow job, duplicate uses, docker tag, pull_request_target, with.script
        wf_bypasses = """name: BypassSuite
on:
  pull_request_target:
permissions: { contents: read }
jobs:
  real-job:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo ok &&
          echo "${{ github.event.pull_request.title }}"
      - run: echo "${{ format('{0}{1}', '}}', github.event.issue.title) }}"
      - run: echo '${{ toJSON(github) }}'
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
      - uses: docker://alpine:latest
      - uses: actions/github-script@60a0d83039c74a4aee543508d2ffcb1c3799cdea
        with:
          script: |
            console.log('${{ github.event.issue.title }}')
  evil-flow: { runs-on: ubuntu-latest, steps: [{ uses: actions/checkout@v4 }] }
"""
        _, errs = mod._parse_workflow(wf_bypasses, "bypass.yml")
        self.assertTrue(any("pull_request_target" in e for e in errs), errs)
        self.assertGreaterEqual(len([e for e in errs if "unsafe shell interpolation" in e]), 4, errs)
        self.assertTrue(any("duplicate step key 'uses'" in e for e in errs), errs)
        self.assertTrue(any("persist-credentials: false" in e for e in errs), errs)
        self.assertTrue(any("unpinned docker action" in e for e in errs), errs)
        self.assertTrue(any("flow-style or inline job mapping" in e for e in errs), errs)

        # Dependabot: duplicate updates, nested schedule.foo.interval, open-pull-requests-limit: 0; valid ignore list passes
        with self._temp_repo() as root:
            dep = root / ".github/dependabot.yml"
            dep.write_text(
                'version: 2\n'
                'updates:\n'
                '  - package-ecosystem: "github-actions"\n'
                '    directory: "/"\n'
                '    schedule:\n'
                '      interval: "weekly"\n'
                '    ignore:\n'
                '      - dependency-name: "foo"\n',
                encoding="utf-8",
            )
            self.assertEqual(mod.check_dependabot(root), [])

            dep.write_text(
                'version: 2\n'
                'updates:\n'
                '  - package-ecosystem: "github-actions"\n'
                '    directory: "/"\n'
                '    open-pull-requests-limit: 0\n'
                '    schedule:\n'
                '      foo:\n'
                '        interval: "weekly"\n'
                'updates:\n'
                '  - package-ecosystem: "npm"\n'
                '    directory: "/"\n'
                '    schedule:\n'
                '      interval: "daily"\n',
                encoding="utf-8",
            )
            errs_dep = mod.check_dependabot(root)
            self.assertTrue(any("duplicate top-level key 'updates'" in e for e in errs_dep), errs_dep)
            self.assertTrue(any("nested mapping 'foo' inside 'schedule'" in e for e in errs_dep), errs_dep)
            self.assertTrue(any("open-pull-requests-limit" in e for e in errs_dep), errs_dep)

        # Ruleset: enforcement=disabled, exclude main, duplicate JSON keys, bypass_actors non-empty
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["enforcement"] = "disabled"
            data["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
            data["bypass_actors"] = [{"actor_id": 1}]
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs_rs = mod.check_repo(root)
            self.assertTrue(any("'enforcement' must be 'active'" in e for e in errs_rs), errs_rs)
            self.assertTrue(any("exclude' must not exempt default branch" in e for e in errs_rs), errs_rs)
            self.assertTrue(any("'bypass_actors'" in e for e in errs_rs), errs_rs)

            rs.write_text('{"name": "a", "name": "b"}', encoding="utf-8")
            errs_dup = mod.check_repo(root)
            self.assertTrue(any("duplicate JSON key" in e for e in errs_dup), errs_dup)

    def test_adv_r2_nested_md_link_with_dup_tojson_inputs_fnmatch_and_empty_pr_contexts(self) -> None:
        # P1-1: nested [![b](img)](javascript:alert(1)) in SUPPORT.md rejected
        with self._temp_repo() as root:
            sp = root / "SUPPORT.md"
            sp.write_text(
                sp.read_text(encoding="utf-8")
                + "\n[![b](https://img.shields.io/badge/a-b-005596)](javascript:alert(1))\n",
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("disallowed link scheme" in e for e in errs), errs)

        # P2-4, P2-5, P2-8: duplicate persist-credentials, multiline flow with:, toJSON(inputs), duplicate jobs/job-id
        wf = """name: R2Bypasses
on: [pull_request]
permissions: { contents: read }
jobs:
  j1:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
          persist-credentials: true
      - run: echo '${{ toJSON(inputs) }}'
      - uses: actions/github-script@60a0d83039c74a4aee543508d2ffcb1c3799cdea
        with: {
          script: "console.log('hi')"
        }
  j1:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo dup
jobs:
  j2:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo dup-jobs
"""
        _, errs_wf = mod._parse_workflow(wf, "r2.yml")
        self.assertTrue(any("duplicate 'with' key 'persist-credentials'" in e for e in errs_wf), errs_wf)
        self.assertTrue(any("persist-credentials: false" in e for e in errs_wf), errs_wf)
        self.assertTrue(any("unsafe shell interpolation" in e for e in errs_wf), errs_wf)
        self.assertTrue(any("unsupported or multiline flow-style 'with:'" in e for e in errs_wf), errs_wf)
        self.assertTrue(any("duplicate job id 'j1'" in e for e in errs_wf), errs_wf)
        self.assertTrue(any("duplicate top-level 'jobs:'" in e for e in errs_wf), errs_wf)

        # P2-6, P2-7, P3-11: empty PR contexts fails ruleset check, fnmatch exclude fails, quoted dependabot version fails
        with self._temp_repo() as root:
            wf_path = root / ".github/workflows/brand-assets.yml"
            wf_path.write_text(
                wf_path.read_text(encoding="utf-8").replace("  pull_request:\n", ""),
                encoding="utf-8",
            )
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["conditions"]["ref_name"]["exclude"] = ["refs/heads/m*"]
            rs.write_text(json.dumps(data), encoding="utf-8")
            dep = root / ".github/dependabot.yml"
            dep.write_text(dep.read_text(encoding="utf-8").replace("version: 2", 'version: "2"'), encoding="utf-8")

            errs_all = mod.check_repo(root)
            self.assertTrue(any("not found in workflow jobs" in e for e in errs_all), errs_all)
            self.assertTrue(any("exclude' must not exempt default branch" in e for e in errs_all), errs_all)
            self.assertTrue(any("'version' must be 2" in e for e in errs_all), errs_all)


if __name__ == "__main__":
    unittest.main()
