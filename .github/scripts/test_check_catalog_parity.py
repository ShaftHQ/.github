#!/usr/bin/env python3
"""Unit and CLI E2E tests for .github/scripts/check_catalog_parity.py (#22)."""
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

SCRIPT_PATH = Path(__file__).resolve().parent / "check_catalog_parity.py"
REPO_ROOT = SCRIPT_PATH.parents[2]

spec = importlib.util.spec_from_file_location("check_catalog_parity", SCRIPT_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules["check_catalog_parity"] = mod
spec.loader.exec_module(mod)


class CatalogParityTests(unittest.TestCase):
    @contextlib.contextmanager
    def _temp_repo(self):
        td = Path(tempfile.mkdtemp(prefix="shafthq-catalog-test-"))
        try:
            root = td / "repo"
            shutil.copytree(REPO_ROOT / "profile", root / "profile")
            dst_rs = root / ".github" / "rulesets" / "main-brand-assets.json"
            dst_rs.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / ".github/rulesets/main-brand-assets.json", dst_rs)
            yield root
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_live_repo_passes(self) -> None:
        self.assertEqual(mod.check_repo(REPO_ROOT), [])

    def test_rejects_missing_chaos_vr_or_product_drift_in_catalog(self) -> None:
        with self._temp_repo() as root:
            cat_path = root / "profile" / "catalog.json"
            data = json.loads(cat_path.read_text(encoding="utf-8"))
            data["products"] = [p for p in data["products"] if p["id"] != "chaos-vr"]
            cat_path.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("chaos-vr" in e for e in errs), errs)

        with self._temp_repo() as root:
            cat_path = root / "profile" / "catalog.json"
            data = json.loads(cat_path.read_text(encoding="utf-8"))
            data["products"][0]["name"] = "ShaftEngine"
            cat_path.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("SHAFT Engine" in e for e in errs), errs)

    def test_rejects_readme_table_drift_and_badge_color_mismatch(self) -> None:
        # Removing Chaos VR row from README table fails parity
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            lines = [ln for ln in rd.read_text(encoding="utf-8").splitlines() if "Chaos VR" not in ln]
            rd.write_text("\n".join(lines) + "\n", encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("Chaos VR" in e and "missing from Active Repositories table" in e for e in errs), errs)

        # Wrong canonical URL in README table fails parity
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace(
                    "https://github.com/AutomatestHQ/chaos-engine",
                    "https://github.com/ShaftHQ/chaos-engine",
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("Chaos Engine" in e and "repo column links" in e for e in errs), errs)

        # Non-Caliber badge color in README fails parity
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace("-005596?", "-FF0000?", 1),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("shields badge color" in e for e in errs), errs)

    def test_rejects_ruleset_parity_drift(self) -> None:
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["rules"] = [r for r in data["rules"] if r.get("type") != "required_signatures"]
            for r in data["rules"]:
                if r.get("type") == "pull_request":
                    r["parameters"]["allowed_merge_methods"] = ["merge", "squash"]
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("required_signatures" in e for e in errs), errs)
            self.assertTrue(any("allowed_merge_methods" in e for e in errs), errs)

    def test_cli_e2e_deterministic_exit_codes(self) -> None:
        ok_res = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(REPO_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertIn("CATALOG_PARITY_PASS", ok_res.stdout)

        with self._temp_repo() as root:
            (root / "profile" / "catalog.json").unlink()
            fail_res = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--root", str(root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(fail_res.returncode, 1, fail_res.stdout)
            self.assertIn("CATALOG_PARITY_FAIL", fail_res.stderr)

    def test_adv_r1_regressions_badge_bypasses_html5_comment_table_and_ruleset_hardening(self) -> None:
        # ?color= override, trailing dot host, %2D encoding, Markdown badge image, --!> comment bypass
        badge_cases = (
            '<img src="https://img.shields.io/badge/a-b-005596?labelColor=0F172A&color=FF0000" alt="bad">',
            '<img src="https://img.shields.io./badge/a-b-FF0000?labelColor=0F172A" alt="bad">',
            '<img src="https://img.shields.io/badge/a%2Db%2DFF0000?labelColor=0F172A" alt="bad">',
            '![bad](https://img.shields.io/badge/a-b-FF0000?labelColor=0F172A)',
            '<!-- hide --!><img src="https://img.shields.io/badge/a-b-FF0000?labelColor=0F172A"><!-- end -->',
        )
        for sn in badge_cases:
            with self.subTest(sn=sn), self._temp_repo() as root:
                rd = root / "profile" / "README.md"
                rd.write_text(rd.read_text(encoding="utf-8") + f"\n{sn}\n", encoding="utf-8")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

        # Extra HTML <a> link inside product table cell is caught
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace(
                    "[`AutomatestHQ/chaos-cut`](https://github.com/AutomatestHQ/chaos-cut)",
                    '[`AutomatestHQ/chaos-cut`](https://github.com/AutomatestHQ/chaos-cut) <a href="https://evil.example/">x</a>',
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("Chaos Cut" in e and "repo column links" in e for e in errs), errs)

        # Ruleset: enforcement=disabled, exclude main, duplicate pull_request rule, duplicate JSON key
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["enforcement"] = "disabled"
            data["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
            data["rules"].insert(
                0,
                {
                    "type": "pull_request",
                    "parameters": {"allowed_merge_methods": ["squash"], "required_review_thread_resolution": False},
                },
            )
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("enforcement must be 'active'" in e for e in errs), errs)
            self.assertTrue(any("exclude must not exempt default branch" in e for e in errs), errs)
            self.assertTrue(any("duplicate rule type 'pull_request'" in e for e in errs), errs)

        with self._temp_repo() as root:
            cat = root / "profile" / "catalog.json"
            cat.write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("duplicate JSON key" in e for e in errs), errs)

    def test_adv_r2_nested_badge_link_in_table_and_fnmatch_ruleset_exclude(self) -> None:
        # P1-1: nested [![b](img)](evil) inside product table cell caught
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace(
                    "[`AutomatestHQ/chaos-cut`](https://github.com/AutomatestHQ/chaos-cut)",
                    "[`AutomatestHQ/chaos-cut`](https://github.com/AutomatestHQ/chaos-cut) [![b](https://img.shields.io/badge/a-b-005596?labelColor=0F172A)](https://evil.example/)",
                ),
                encoding="utf-8",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("Chaos Cut" in e and "repo column links" in e for e in errs), errs)

        # P2-7: fnmatch exclude glob covering refs/heads/main caught
        with self._temp_repo() as root:
            rs = root / ".github/rulesets/main-brand-assets.json"
            data = json.loads(rs.read_text(encoding="utf-8"))
            data["conditions"]["ref_name"]["exclude"] = ["refs/heads/m*"]
            rs.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("exclude must not exempt default branch" in e for e in errs), errs)

    def test_enforces_canonical_docs_routes_badge_cap_and_shaft_partition(self) -> None:
        # 1. Reverting any public Chaos product docsUrl away from canonical docs.automatest.org/<route> fails closed.
        for pid, bad_url in (
            ("chaos-vr", "https://github.com/AutomatestHQ/chaos-vr/tree/main/docs/adr"),
            ("chaos-terminal", "https://docs.automatest.org/"),
            ("chaos-control", "https://github.com/AutomatestHQ/chaos-control"),
            ("chaos-cut", "https://github.com/AutomatestHQ/chaos-cut"),
        ):
            with self.subTest(pid=pid), self._temp_repo() as root:
                cat_path = root / "profile" / "catalog.json"
                data = json.loads(cat_path.read_text(encoding="utf-8"))
                for p in data["products"]:
                    if p["id"] == pid:
                        p["docsUrl"] = bad_url
                cat_path.write_text(json.dumps(data), encoding="utf-8")
                errs = mod.check_repo(root)
                self.assertTrue(any(f"products[{pid}].docsUrl" in e for e in errs), errs)
                self.assertTrue(any(f"public product '{pid}' must declare a canonical" in e for e in errs), errs)

        # 2. Exceeding 5 badges, non-flat-square style, or SHAFT-forbidden hex (#C4162A / #526378) fails closed.
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            extra = (
                '\n<img src="https://img.shields.io/badge/a-b-005596?style=flat-square&labelColor=0F172A" alt="a">'
                '\n<img src="https://img.shields.io/badge/c-d-00335C?style=plastic&labelColor=0F172A" alt="c">\n'
            )
            rd.write_text(rd.read_text(encoding="utf-8") + extra, encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("at most 5 shields badges" in e for e in errs), errs)
            self.assertTrue(any("must be ['flat-square']" in e for e in errs), errs)

        for forbidden_hex in ("C4162A", "526378"):
            with self.subTest(hex=forbidden_hex), self._temp_repo() as root:
                rd = root / "profile" / "README.md"
                rd.write_text(
                    rd.read_text(encoding="utf-8").replace("-005596?", f"-{forbidden_hex}?", 1),
                    encoding="utf-8",
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge color" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
