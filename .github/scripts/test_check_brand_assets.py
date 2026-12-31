#!/usr/bin/env python3
"""Negative and positive unit tests for check_brand_assets.py (ShaftHQ/.github#4)."""
from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

import check_brand_assets as mod

SCRIPT_PATH = Path(__file__).resolve().parent / "check_brand_assets.py"
REPO_ROOT = Path(__file__).resolve().parents[2]
_PICTURE_FIXTURE = (
    "\n<picture>\n"
    '  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-dark.svg">\n'
    '  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg">\n'
    '  <img alt="SHAFT Engine" src="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg" width="449" height="100">\n'
    "</picture>\n"
)


class BrandAssetsHardeningTests(unittest.TestCase):
    def _copy_repo(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        td = tempfile.TemporaryDirectory()
        dst = Path(td.name) / "repo"
        shutil.copytree(REPO_ROOT / "profile", dst / "profile")
        return td, dst

    @contextlib.contextmanager
    def _temp_repo(self) -> Iterator[Path]:
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "repo"
            shutil.copytree(REPO_ROOT / "profile", dst / "profile")
            yield dst

    def _mutate(self, root: Path, rel: str, fn) -> None:
        p = root / rel
        p.write_text(fn(p.read_text(encoding="utf-8")), encoding="utf-8")

    def test_baseline_repo_passes(self) -> None:
        self.assertEqual(mod.check_repo(REPO_ROOT), [])

    # --- P2-1: dark-mode #00335C slab bypasses ---
    def test_dark_style_fill_outside_tile_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-dark.svg",
            lambda s: s.replace('fill="#F8FAFC"', 'style="fill: #00335C "'),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("#00335C" in e for e in errs), errs)

    def test_dark_inherited_group_fill_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-dark.svg",
            lambda s: s.replace(
                '<g transform="translate(283.2,170.4) scale(0.14,-0.14)"><path fill="#F8FAFC"',
                '<g transform="translate(283.2,170.4) scale(0.14,-0.14)" fill="#00335C"><path',
            ),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("#00335C" in e for e in errs), errs)

    def test_dark_circle_outside_tile_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-dark.svg",
            lambda s: s.replace(
                '"/></g></svg>',
                '"/><circle cx="500" cy="100" r="10" fill="#00335C"/></g></svg>',
            ),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("#00335C" in e for e in errs), errs)

    def test_dark_tile_opacity_zero_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-dark.svg",
            lambda s: s.replace('fill="#FFFFFF" stroke=', 'fill="#FFFFFF" opacity="0" stroke='),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("white emblem tile" in e for e in errs), errs)

    def test_dark_overflowing_emblem_path_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-dark.svg",
            lambda s: s.replace(
                'd="M 288 256 L 368 176 H 748 L 840 268 V 356 H 696 V 316 H 392 Z"',
                'd="M 288 256 L 368 176 H 748 L 1200 268 V 356 H 696 V 316 H 392 Z"',
            ),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("overflows white emblem tile" in e for e in errs), errs)

    # --- P2-2: 4/8-digit hex + CSS functional colors ---
    def test_svg_8digit_and_rgb_and_4digit_colors_rejected(self) -> None:
        for bad in ("#06080DFF", "#C4162AFF", "rgb(6, 8, 13)", "rgba(196, 22, 42, 0.9)", "#526378FF"):
            with self.subTest(bad=bad), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/assets/shaft-lockup-light.svg",
                    lambda s, b=bad: s.replace('fill="#181D27"', f'fill="{b}"'),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("lockup sha256" not in e for e in errs), f"expected semantic rejection for {bad}: {errs}")

    def test_svg_style_rgb_and_shaft_526378_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace('fill="#181D27"', 'style="fill: rgb(82, 99, 120)"'),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("#526378" in e for e in errs), errs)

    def test_readme_8digit_and_rgb_legacy_hex_rejected(self) -> None:
        for snippet in ("#06080DFF", "rgb(6, 8, 13)", "rgba(255, 59, 77, 1)"):
            with self.subTest(snippet=snippet), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, sn=snippet: s + f"\n<!-- {sn} -->\n")
                errs = mod.check_repo(root)
                self.assertTrue(errs, f"expected rejection for {snippet}")

    # --- P2-3: geometry checks ---
    def test_groups0_path_and_circle_bbox_overflow_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace(
                'd="M 288 256 L 368 176 H 748 L 840 268 V 356 H 696 V 316 H 392 Z"',
                'd="M -200 256 L 368 176 H 748 L 840 268 V 356 H 696 V 316 H 392 Z"',
            ),
        )
        self.assertTrue(any("overflows canvas" in e for e in mod.check_repo(root)))

        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(
            root2,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace(
                'stroke-width="18"/>',
                'stroke-width="18"/><circle cx="-300" cy="100" r="10" fill="#005596"/>',
            ),
        )
        self.assertTrue(any("overflows canvas" in e for e in mod.check_repo(root2)))

    def test_negative_stroke_width_and_width_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace('stroke-width="18"', 'stroke-width="-4"'),
        )
        self.assertTrue(any("negative" in e for e in mod.check_repo(root)))

        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(
            root2,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace('width="992"', 'width="-10"'),
        )
        self.assertTrue(any("negative" in e for e in mod.check_repo(root2)))

    def test_sw_half_top_left_bottom_overflow_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace('stroke-width="18"', 'stroke-width="320"'),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("overflows canvas" in e for e in errs), errs)

    def test_scale_zero_zero_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/shaft-lockup-light.svg",
            lambda s: s.replace("scale(0.1875)", "scale(0,0)"),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("zero scale" in e for e in errs), errs)

    # --- P2-4: non-UTF-8 README ---
    def test_non_utf8_readme_returns_error_not_crash(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        (root / "profile" / "README.md").write_bytes(b"\xff\xfe\x00bad-utf8")
        errs = mod.check_repo(root)
        self.assertTrue(any("invalid UTF-8" in e for e in errs), errs)

    # --- P2-5: shields colorA=/colorB=/dynamic/.json ---
    def test_shields_colorA_colorB_dynamic_json_rejected(self) -> None:
        urls = [
            "https://img.shields.io/badge/test-msg-005596?colorA=06080D",
            "https://img.shields.io/badge/test-msg-005596?colorB=%23526378",
            "https://img.shields.io/badge/dynamic/json?url=x&label=v&color=C4162AFF",
            "https://img.shields.io/badge/test-00796B.json",
        ]
        for url in urls:
            with self.subTest(url=url), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, u=url: s + f"\n![b]({u})\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

    # --- P2-6: case-insensitive URLs, /profile/assets, stale http/github.com/raw, symlinks, nested fonts ---
    def test_case_insensitive_raw_url_non_main_ref_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/README.md",
            lambda s: s + "\nhttps://raw.githubusercontent.com/shafthq/.github/dev/profile/assets/shaft-lockup-light.svg\n",
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("non-main ref" in e for e in errs), errs)

    def test_leading_slash_profile_assets_broken_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/README.md",
            lambda s: s + '\n<img src="/profile/assets/missing-logo.svg" alt="x">\n',
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("missing-logo.svg" in e for e in errs), errs)

    def test_stale_ext_lockup_http_and_github_raw_rejected(self) -> None:
        for url in (
            "http://raw.githubusercontent.com/AutomatestHQ/shaft/main/shaft-lockup-light.svg",
            "https://github.com/AutomatestHQ/shaft/raw/main/shaft-lockup-dark.svg",
        ):
            with self.subTest(url=url), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, u=url: s + f"\n{u}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("stale external" in e for e in errs), errs)

    def test_non_svg_symlink_escape_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        outside = Path(td.name) / "secret.txt"
        outside.write_text("secret", encoding="utf-8")
        (root / "profile" / "assets" / "leak.txt").symlink_to(outside)
        errs = mod.check_repo(root)
        self.assertTrue(any("symlink" in e for e in errs), errs)

    def test_valid_nested_font_reference_allowed(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/README.md",
            lambda s: s + "\nprofile/assets/fonts/CaliberDisplay-Bold.woff2\n",
        )
        self.assertEqual(mod.check_repo(root), [])

    # --- P3s ---
    def test_css_quote_aware_comments_and_schemes_and_hex_and_automa_test(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s + "\n:root { --x: '/*'; --y: 'ftp://evil'; --z: '*/'; --c: #06080DFF; }\n",
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("forbidden" in e for e in errs), errs)
        self.assertTrue(any("#06080D" in e for e in errs), errs)

        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(root2, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n/* AUTOMA-TEST */\n")
        self.assertTrue(any("AUTOMA-TEST" in e for e in mod.check_repo(root2)))

    def test_css_font_face_tuple_validation(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s.replace("font-weight: 700;", "font-weight: 600;", 1),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("@font-face" in e for e in errs), errs)

    def test_css_mono_delimiter_stack_nested_and_unbalanced_and_quoted_brace(self) -> None:
        # Bad mono family hidden inside deeply nested @media/@supports blocks (no depth clamping)
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        nested = "@media all { " * 12 + ":root { --caliber-font-mono: 'Arial', sans-serif; }" + " }" * 12
        self._mutate(root, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n" + nested + "\n")
        errs = mod.check_repo(root)
        self.assertTrue(any("--caliber-font-mono" in e for e in errs), errs)

        # Unbalanced delimiter
        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(root2, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n:root { --a: (1]; }\n")
        errs2 = mod.check_repo(root2)
        self.assertTrue(any("delimiter" in e for e in errs2), errs2)

        # Quoted brace followed by bad mono declaration
        td3, root3 = self._copy_repo()
        self.addCleanup(td3.cleanup)
        self._mutate(
            root3,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s.replace(
                "--caliber-font-mono: 'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;",
                "--x: '}'; --caliber-font-mono: 'Comic Sans', monospace;",
            ),
        )
        errs3 = mod.check_repo(root3)
        self.assertTrue(any("--caliber-font-mono" in e for e in errs3), errs3)

        # Unclosed CSS comment and unclosed CSS string
        td4, root4 = self._copy_repo()
        self.addCleanup(td4.cleanup)
        self._mutate(root4, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n/* unclosed")
        self.assertTrue(any("unclosed CSS comment" in e for e in mod.check_repo(root4)))

        td5, root5 = self._copy_repo()
        self.addCleanup(td5.cleanup)
        self._mutate(root5, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n:root { --x: 'unclosed; }\n")
        self.assertTrue(any("unclosed CSS string" in e for e in mod.check_repo(root5)))

    def test_svg_backslash_and_file_ftp_vbscript_rejected(self) -> None:
        for attr_val in (r"fill: \75rl(x)", "file:///etc/passwd", "ftp://example.com", "vbscript:x"):
            with self.subTest(attr_val=attr_val), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/assets/shaft-lockup-light.svg",
                    lambda s, av=attr_val: s.replace('role="img"', f'role="img" style="{av}"'),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("lockup sha256" not in e for e in errs), f"expected semantic rejection for {attr_val}: {errs}")

    def test_strict_cursor_path_parser_rejects_junk_and_bad_commas(self) -> None:
        for bad_d in ("M 0 0; L 10 10", "M 0,,0 L 10 10", "M 0 0 L 10", "M 0 0 Z 5", "M 0 0,"):
            with self.subTest(bad_d=bad_d):
                with self.assertRaises(ValueError):
                    mod._path_bbox(bad_d, mod.IDENTITY)

    def test_manifest_rejects_extra_entry_and_bad_metadata(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
        data = json.loads(mp.read_text(encoding="utf-8"))
        data["schema"] = "wrong/v9"
        data["version"] = "0.0.1"
        data["fontSuiteId"] = "other"
        extra = dict(data["fonts"][0])
        extra["family"] = "Rogue Font"
        data["fonts"].append(extra)
        mp.write_text(json.dumps(data), encoding="utf-8")
        errs = mod.check_repo(root)
        self.assertTrue(any("schema=" in e for e in errs), errs)
        self.assertTrue(any("version=" in e for e in errs), errs)
        self.assertTrue(any("fontSuiteId=" in e for e in errs), errs)
        self.assertTrue(any("non-canonical" in e for e in errs), errs)

    def test_html_comment_stripped_before_title_case_and_picture_dims(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/README.md",
            lambda s: s.replace("Chaos Hub", "<!-- Chaos Hub -->"),
        )
        errs = mod.check_repo(root)
        self.assertTrue(any("Chaos Hub" in e for e in errs), errs)

        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(
            root2,
            "profile/README.md",
            lambda s: (s + _PICTURE_FIXTURE).replace('width="449" height="100"', 'width="449" height="200"'),
        )
        errs2 = mod.check_repo(root2)
        self.assertTrue(any("ratio" in e for e in errs2), errs2)

        td3, root3 = self._copy_repo()
        self.addCleanup(td3.cleanup)
        self._mutate(
            root3,
            "profile/README.md",
            lambda s: (s + _PICTURE_FIXTURE).replace('width="449" height="100"', 'width="0" height="100"'),
        )
        errs3 = mod.check_repo(root3)
        self.assertTrue(any("positive integer" in e for e in errs3), errs3)

        td4, root4 = self._copy_repo()
        self.addCleanup(td4.cleanup)
        self._mutate(
            root4,
            "profile/README.md",
            lambda s: (s + _PICTURE_FIXTURE).replace('width="449" height="100"', 'width="449px" height="100"'),
        )
        errs4 = mod.check_repo(root4)
        self.assertTrue(any("positive integer" in e for e in errs4), errs4)

    # --- Adv R1 regressions (5 P2 + P3) ---
    def test_r1_duplicate_style_important_and_opacity_bypass_rejected(self) -> None:
        cases = [
            ('fill="#F8FAFC"', 'style="fill: #00335C !important; fill: #F8FAFC"'),
            ('fill="#FFFFFF" stroke=', 'style="opacity: 0 !important; opacity: 1" fill="#FFFFFF" stroke='),
            ('fill="#FFFFFF" stroke=', 'style="fill: #00335C !important; fill: #FFFFFF" stroke='),
        ]
        for old, new in cases:
            with self.subTest(new=new), self._temp_repo() as root:
                self._mutate(root, "profile/assets/shaft-lockup-dark.svg", lambda s, o=old, n=new: s.replace(o, n))
                errs = mod.check_repo(root)
                self.assertTrue(any("lockup sha256" not in e for e in errs), f"expected semantic rejection for {new}: {errs}")

    def test_r1_nested_svg_and_style_transform_d_clip_rejected(self) -> None:
        nested_svg = (
            '"/>'
            '<svg x="3000" y="0" width="900" height="900">'
            '<path fill="#00335C" d="M 0 0 L 10 10 Z"/>'
            '</svg></g></svg>'
        )
        cases = [
            ('"/></g></svg>', nested_svg),
            ('fill="#00335C" d=', 'fill="#00335C" style="transform: translate(1500px, 0px)" d='),
            ('fill="#00335C" d=', 'fill="#00335C" style="d: path(\'M 2000 2000 L 3000 3000 Z\')" d='),
            ('fill="#FFFFFF" stroke=', 'fill="#FFFFFF" style="clip-path: inset(50%)" stroke='),
            ('fill="#FFFFFF" stroke=', 'fill="#FFFFFF" visibility="collapse" stroke='),
        ]
        for old, new in cases:
            with self.subTest(new=new), self._temp_repo() as root:
                self._mutate(root, "profile/assets/shaft-lockup-dark.svg", lambda s, o=old, n=new: s.replace(o, n, 1))
                errs = mod.check_repo(root)
                self.assertTrue(any("lockup sha256" not in e for e in errs), f"expected semantic rejection for {new}: {errs}")

    def test_r1_invalid_root_group_stroke_width_no_crash(self) -> None:
        for target, repl in (
            ('aria-label="SHAFT Engine"', 'aria-label="SHAFT Engine" stroke-width="inherit"'),
            ('<g transform="translate(24,24) scale(0.1875)">', '<g transform="translate(24,24) scale(0.1875)" stroke-width="abc">'),
        ):
            with self.subTest(repl=repl), self._temp_repo() as root:
                self._mutate(root, "profile/assets/shaft-lockup-light.svg", lambda s, t=target, r=repl: s.replace(t, r, 1))
                errs = mod.check_repo(root)
                self.assertTrue(any("stroke-width" in e for e in errs), errs)

    def test_r1_shields_rgb_parens_protocol_relative_entity_and_5digit_rejected(self) -> None:
        urls = [
            "![b](https://img.shields.io/badge/a-b-blue?color=rgb(196,22,42))",
            "![b](https://img.shields.io/badge/a-b-rgb(196,22,42))",
            "![b](https://img.shields.io/badge/a-b-blue?color=hsl(353.1,79.8%,42.7%))",
            "![b](https://img.shields.io/badge/a-b-blue?labelColor=rgb(82,99,120))",
            "![b](https://img.shields.io/badge/a-b-blue?color=rgb(0,121,107))",
            "![b](https://img.shields.io/badge/a-b-blue?color=06080)",
            "![b](//img.shields.io/badge/a-b-00796B)",
            "![b](https://img.shields.io&#x2f;badge/a-b-00796B)",
        ]
        for md in urls:
            with self.subTest(md=md), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, m=md: s + f"\n{m}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

    def test_r1_asset_url_encoding_traversal_stale_and_nested_symlink(self) -> None:
        snippets = [
            "https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/%2e%2e/README.md",
            '<img src="../../profile/assets/missing.svg" alt="x">',
            '<img src="/./profile/assets/missing.svg" alt="x">',
            '<img srcset="a.svg 1x,profile/assets/missing.svg 2x" alt="x">',
            "//raw.githubusercontent.com/AutomatestHQ/shaft/main/shaft-lockup-light.svg",
            "https://raw.github.com/AutomatestHQ/shaft/main/shaft-lockup-light.svg",
            "https://raw.githubusercontent.com/AutomatestHQ/shaft/main/shaft%2Dlockup%2Dlight.svg",
        ]
        for sn in snippets:
            with self.subTest(sn=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(errs, f"expected rejection for {sn}")

        td_sym, root_sym = self._copy_repo()
        self.addCleanup(td_sym.cleanup)
        sub = root_sym / "profile" / "assets" / "sub"
        sub.mkdir()
        outside = Path(td_sym.name) / "outside.txt"
        outside.write_text("x", encoding="utf-8")
        (sub / "leak.txt").symlink_to(outside)
        self.assertTrue(any("symlink" in e for e in mod.check_repo(root_sym)))

    def test_r1_p3_quoted_monospace_html5_comment_entities_is_root_and_srcset(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s.replace(", monospace;", ", 'monospace';"),
        )
        self.assertTrue(any("unquoted monospace" in e for e in mod.check_repo(root)))

        td2, root2 = self._copy_repo()
        self.addCleanup(td2.cleanup)
        self._mutate(
            root2,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s + "\n:is(:root) { --caliber-font-mono: 'IBM Plex Mono', 'Courier New', monospace; }\n",
        )
        self.assertTrue(any("--caliber-font-mono" in e for e in mod.check_repo(root2)))

        td3, root3 = self._copy_repo()
        self.addCleanup(td3.cleanup)
        self._mutate(root3, "profile/README.md", lambda s: s + "\n<!--> ChaosEngine -->\n")
        self.assertTrue(any("ChaosEngine" in e for e in mod.check_repo(root3)))

        td4, root4 = self._copy_repo()
        self.addCleanup(td4.cleanup)
        self._mutate(root4, "profile/README.md", lambda s: s + "\nAUTOMA&#x2d;TEST\n&#x23;06080D\n")
        errs4 = mod.check_repo(root4)
        self.assertTrue(any("AUTOMA-TEST" in e for e in errs4), errs4)
        self.assertTrue(any("#06080D" in e for e in errs4), errs4)

        td5, root5 = self._copy_repo()
        self.addCleanup(td5.cleanup)
        self._mutate(
            root5,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s.replace("font-display: swap;", "font-display: swap; unicode-range: U+0000-00FF;", 1),
        )
        self.assertTrue(any("unicode-range" in e for e in mod.check_repo(root5)))

        td6, root6 = self._copy_repo()
        self.addCleanup(td6.cleanup)
        self._mutate(
            root6,
            "profile/README.md",
            lambda s: (s + _PICTURE_FIXTURE).replace(
                'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-dark.svg"',
                'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-dark.svg 1x, https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-dark.svg 2x"',
            ),
        )
        self.assertTrue(any("ratio" in e for e in mod.check_repo(root6)))

        with self.assertRaises(ValueError):
            mod._path_bbox("Z", mod.IDENTITY)
        cols, errs_slash = mod._normalize_colors_with_alpha("rgb(0, 85, 150 /)")
        self.assertTrue(errs_slash, cols)
        cols_turn, errs_turn = mod._normalize_colors_with_alpha("hsl(0.985turn, 100%, 61.6%)")
        self.assertEqual(errs_turn, [])
        self.assertTrue(cols_turn)

    # --- Adv R2 P2 class closures ---
    def test_r2_rgb_and_hsl_numeric_overflow_rejected_no_crash(self) -> None:
        for bad in ("rgb(1e308%, 0%, 0%)", "hsl(1e308rad, 50%, 50%)"):
            with self.subTest(bad=bad):
                cols, errs = mod._normalize_colors_with_alpha(bad)
                self.assertEqual(cols, [])
                self.assertTrue(errs, f"expected parse error for {bad}")
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(root, "profile/README.md", lambda s: s + "\nrgb(1e308%, 0%, 0%)\n")
        self.assertTrue(any("invalid color" in e for e in mod.check_repo(root)))

    def test_r2_picture_huge_dimensions_rejected_no_crash(self) -> None:
        for huge in ("9" * 400, "9" * 5000):
            with self.subTest(digits=len(huge)), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/README.md",
                    lambda s, h=huge: (s + _PICTURE_FIXTURE).replace('width="449"', f'width="{h}"'),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("positive integer" in e for e in errs), errs)

    def test_r2_non_finite_transform_overflow_rejected(self) -> None:
        for target, repl in (
            ('aria-label="SHAFT Engine"', 'aria-label="SHAFT Engine" transform="scale(1e200) scale(1e200)"'),
            ('fill="#00335C" d=', 'fill="#00335C" transform="scale(1e200) scale(1e200)" d='),
        ):
            with self.subTest(target=target), self._temp_repo() as root:
                self._mutate(root, "profile/assets/shaft-lockup-dark.svg", lambda s, t=target, r=repl: s.replace(t, r, 1))
                errs = mod.check_repo(root)
                self.assertTrue(any("non-finite" in e or "geometry" in e for e in errs), errs)

    def test_r2_css_l2_individual_transform_and_hiding_style_props_rejected(self) -> None:
        for st in (
            "translate: 1500px 0px",
            "rotate: 180deg",
            "scale: 0",
            "filter: opacity(0)",
            "-webkit-clip-path: inset(100%)",
            "mask-image: linear-gradient(transparent, transparent)",
            "content-visibility: hidden",
        ):
            with self.subTest(st=st), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/assets/shaft-lockup-dark.svg",
                    lambda s, prop=st: s.replace('fill="#FFFFFF" stroke=', f'fill="#FFFFFF" style="{prop}" stroke=', 1),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("style property" in e for e in errs), errs)

    def test_r2_shields_spaced_rgb_hsl_in_html_and_angle_md_rejected(self) -> None:
        snippets = [
            '<img src="https://img.shields.io/badge/a-b-blue?color=rgb(196, 22, 42)" alt="x">',
            '<img src="https://img.shields.io/badge/a-b-blue?color=rgb(0, 121, 107)" alt="x">',
            '<img src="https://img.shields.io/badge/a-b-rgb(0, 121, 107)" alt="x">',
            '<img src="https://img.shields.io/badge/a-b-blue?color=hsl(353.1, 79.8%, 42.7%)" alt="x">',
            '![b](<https://img.shields.io/badge/a-b-blue?color=rgb(0, 121, 107)>)',
            'https://img.shields.io&#x2f;badge/a-b-blue?color=rgb(196, 22, 42)',
        ]
        for sn in snippets:
            with self.subTest(sn=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)
        self.assertIsNotNone(mod._check_badge_token("rgb"))

    # --- PDCA-3 RSI-SHQ-PDCA2 (8 residual Adv R2 P3 checks) ---
    def test_p3_1_dark_white_tile_multi_token_and_parse_error_rejected(self) -> None:
        for bad_fill in (
            "bogus #FFFFFF",
            "#FFFFFF bogus",
            "#FFFFFF #000000",
            "rgb(255, 255, 255 / 1)",
            "rgb(255px, 255px, 255px)",
            "rgb (255, 255, 255)",
        ):
            with self.subTest(bad_fill=bad_fill), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/assets/shaft-lockup-dark.svg",
                    lambda s, bf=bad_fill: s.replace('fill="#FFFFFF" stroke=', f'fill="{bf}" stroke=', 1),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("white emblem tile" in e for e in errs), errs)

    def test_p3_2_raw_url_unq_and_local_asset_prefix_segments_rejected(self) -> None:
        cases = [
            ("https://github.com/ShaftHQ/.github/%62lob/dev/profile/assets/shaft-lockup-light.svg", "non-main ref"),
            ("https://raw.githubusercontent.com/ShaftHQ/.github/dev%2fprofile%2fassets%2fshaft-lockup-light.svg", "non-main ref"),
            ('<img src="foo/../profile/assets/missing.svg" alt="x">', "broken or escaped"),
            ('<img src="foo/assets/missing.svg" alt="x">', "broken or escaped"),
            ('<img src="foo/assets%2fmissing.svg" alt="x">', "broken or escaped"),
            ('<img src="profile%2fassets%2fmissing.svg" alt="x">', "broken or escaped"),
            ('<img src="foo%20bar/assets/missing.svg" alt="x">', "broken or escaped"),
            ('<img src="foo+bar/assets/missing.svg" alt="x">', "broken or escaped"),
            ("`foo/assets/missing.svg`", "broken or escaped"),
            ("[x](<foo/assets/missing.svg>)", "broken or escaped"),
        ]
        for sn, needle in cases:
            with self.subTest(sn=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any(needle in e for e in errs), errs)

    def test_p3_3_picture_img_srcset_ratio_mismatch_rejected(self) -> None:
        cases = [
            'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-light.svg 2x" width="449" height="100">',
            'srcset="foo/../profile/assets/automatest-lockup-light.svg 2x" width="449" height="100">',
            'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-light.svg?v=1 2x" width="449" height="100">',
            'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-light.svg#x 2x" width="449" height="100">',
            'srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-light.svg 2x" srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg 1x" width="449" height="100">',
        ]
        for repl in cases:
            with self.subTest(repl=repl), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/README.md",
                    lambda s, r=repl: (s + _PICTURE_FIXTURE).replace('width="449" height="100">', r, 1),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("ratio" in e for e in errs), errs)

    def test_p3_4_forbidden_pascal_case_html_entity_rejected(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(root, "profile/README.md", lambda s: s + "\nChaos&#x45;ngine\n")
        errs = mod.check_repo(root)
        self.assertTrue(any("ChaosEngine" in e for e in errs), errs)

    def test_p3_5_shields_edge_cases_rejected(self) -> None:
        import time

        t0 = time.monotonic()
        urls = mod._extract_shields_urls("https://img.shields.io/" * 5000)
        self.assertEqual(len(urls), 1)
        self.assertLess(time.monotonic() - t0, 1.0)

        snippets = [
            "![b](https://img.shields.io/badge/a-(x(y))-00796B)",
            r"![b](https://img.shields.io/badge/a-\(x-00796B)",
            r"![b](https://img.shields.io/badge/a-\(x-teal)",
            r"![b](https://img.shields.io/badge/a-\(x-blue?color=teal)",
            "![b](https://img.shields.io./badge/a-b-00796B)",
            "![b](https://img.shields.io/badge/a-b-00796B/)",
            "![b](https://img.shields.io/badge/a-b-00796B.svg/)",
            "![b](https://img.shields.io/badge/a-b-&#x9;00796B)",
            "![b](ht&#x9;tps://img.shields.io/badge/a-b-00796B)",
            "![b](https://img.sh&#xA;ields.io/badge/a-b-00796B)",
            "![b](https://img.sh&#xD;ields.io/badge/a-b-00796B)",
            "![b](https://img.sh&NewLine;ields.io/badge/a-b-00796B)",
            "![b](<https://img.sh&#xA;ields.io/badge/a-b-00796B>)",
            '<img src="https://img.shields.io/badge/a-b-blue?color=00&Tab;796B" alt="x">',
            '<img srcset="https://img.shields.io&#x2f;badge/a-b-blue?color=00&#xA;796B 1x" alt="x">',
            "![b](https://img.shields.io/badge/a-b-teal)",
            "![b](https://img.shields.io/badge/a-b-blue?color=teal)",
            "![b](https://img.shields.io/badge/a-b-blue?logoColor=TEAL)",
        ]
        for sn in snippets:
            with self.subTest(sn=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

    def test_p3_6_css_root_extra_not_counted_as_root(self) -> None:
        td, root = self._copy_repo()
        self.addCleanup(td.cleanup)
        self._mutate(
            root,
            "profile/assets/fonts/caliber-duo.css",
            lambda s: s + "\n:root-extra { --caliber-font-mono: 'IBM Plex Mono', monospace; }\n",
        )
        self.assertEqual(mod.check_repo(root), [])

    def test_p3_7_mixed_comma_and_slash_rgb_rejected(self) -> None:
        for bad in (
            "rgb(0, 85, 150 / 0.5)",
            "rgba(0 85 150, 0.5)",
            "rgb(0 85 150 0.5)",
            "rgb(0, 85 / 150, 0.5)",
            "rgb(255px, 255px, 255px)",
            "rgba(255, 255, 255, 1px)",
            "hsl(0px, 0%, 100%)",
            "rgb(100%, 255, 255)",
            "rgb (255, 255, 255)",
        ):
            with self.subTest(bad=bad):
                cols, errs = mod._normalize_colors_with_alpha(bad)
                self.assertEqual(cols, [])
                self.assertTrue(errs, f"expected parse error for {bad}")
        cols_ok, errs_ok = mod._normalize_colors_with_alpha("rgb(0 85 150 / 0.5)")
        self.assertEqual(errs_ok, [])
        self.assertEqual(cols_ok, [("#005596", 0.5)])

    def test_p3_8_nested_non_symlink_extra_svg_rejected(self) -> None:
        for rel in ("sub/rogue.svg", "sub/.svg"):
            with self.subTest(rel=rel), self._temp_repo() as root:
                target = root / "profile" / "assets" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
                errs = mod.check_repo(root)
                self.assertTrue(any(rel in e for e in errs), errs)

    # --- Issue #8: residual P3 hardening ---
    def test_issue8_1_external_url_percent20_and_protocol_relative_no_false_positive(self) -> None:
        ok_snippets = [
            "https://example.com/my%20dir/assets/logo.svg",
            "[ext](https://example.com/foo%20bar/profile/assets/demo.svg)",
            "[ext](//example.com/foo/assets/logo.svg)",
            "[ext](//example.com/my%20dir/assets/logo.svg)",
            '<img src="//example.com/assets/demo.svg" alt="ok">',
            "https:%2F%2Fexample.com/my%20dir/assets/logo.svg",
            "//example.xn--p1ai/my%20dir/assets/logo.svg",
            "//127.0.0.1/my%20dir/assets/logo.svg",
        ]
        for sn in ok_snippets:
            with self.subTest(ok=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertEqual(errs, [], errs)

        bad_cases = [
            ('<img src="foo%20bar/assets/missing.svg" alt="x">', "broken or escaped"),
            ('<img src="//profile/assets/missing.svg" alt="x">', "broken or escaped"),
            ('<img src="foo/https://example.com/assets/missing.svg" alt="x">', "broken or escaped"),
            ("//raw.githubusercontent.com/ShaftHQ/.github/dev/profile/assets/shaft-lockup-light.svg", "non-main ref"),
        ]
        for sn, needle in bad_cases:
            with self.subTest(bad=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any(needle in e for e in errs), errs)

    def test_issue8_2_extract_svg_name_percent20_srcset_ratio_mismatch_rejected(self) -> None:
        self.assertIsNone(mod._extract_svg_name_from_ref("//example.com/profile/assets/automatest-lockup-light.svg"))
        self.assertEqual(
            mod._extract_svg_name_from_ref("foo%20bar/profile/assets/shaft-lockup-light.svg"),
            "shaft-lockup-light.svg",
        )
        cases = [
            'srcset="foo%20bar/profile/assets/automatest-lockup-light.svg 2x" width="449" height="100">',
            'srcset="foo%2520bar/profile/assets/automatest-lockup-light.svg 2x" width="449" height="100">',
            'srcset="foo%20bar/profile%2fassets%2fautomatest-lockup-light.svg 2x" width="449" height="100">',
            'srcset="foo%20bar/../profile/assets/automatest-lockup-light.svg?v=1 2x" width="449" height="100">',
        ]
        for repl in cases:
            with self.subTest(repl=repl), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/README.md",
                    lambda s, r=repl: (s + _PICTURE_FIXTURE).replace('width="449" height="100">', r, 1),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("ratio" in e for e in errs), errs)

    def test_issue8_3_shields_escapes_nested_url_unbalanced_paren_and_suffixes(self) -> None:
        import time

        t0 = time.monotonic()
        urls = mod._extract_shields_urls("https://img.shields.io/(" * 5000)
        self.assertEqual(len(urls), 5000)
        self.assertLess(time.monotonic() - t0, 1.0)

        bad_snippets = [
            r"![b](https://img.shields.io/badge/a-b-00796B\))",
            r"![b](https://img.shields.io/badge/a-b-00796B\\))",
            r"![b](https://img.shields.io/badge/a-b-00796B\)",
            r"![b](https://img.shields.io/badge/a-b-00796B\\)",
            r"![b](https://img.shields.io/badge/a-b-blue?color=00796B\))",
            r"![b](https://img.shields.io/badge/a-b-blue?color=00796B\\))",
            "![b](https://img.shields.io/badge/a-b-blue?url=https://img.shields.io/badge/c-d-00796B)",
            "![b](https://img.shields.io/badge/a-b-blue?url=https://img.shields.io/badge/c-d-00796B&style=flat)",
            "![b](https://img.shields.io/endpoint?url=https%3A%2F%2Fimg.shields.io%2Fbadge%2Fc-d-00796B)",
            "![b](https://img.shields.io/endpoint?url=https://img.shields.io/badge/c-d-blue?color=00796B)",
            "![a](https://img.shields.io/badge/a-(x-blue)![b](https://img.shields.io/badge/c-d-00796B)",
            "![a](https://img.shields.io/badge/a-(x-00796B)![b](https://img.shields.io/badge/c-d-blue)",
            "![a](https://img.shields.io/badge/a-(x-00796B)[docs](https://docs.automatest.org/)",
            "![a](https://img.shields.io/badge/a-(x-00796B)[my-docs](https://docs.automatest.org/)",
            "![a](https://img.shields.io/badge/a-(x-00796B)![b[1]](https://img.shields.io/badge/c-d-blue)",
            "![a](https://img.shields.io/badge/a-(x-blue?color=00796B)![b[1]](https://img.shields.io/badge/c-d-blue)",
            "![a](https://img.shields.io/badge/a-(x-00796B)foo(https://img.shields.io/badge/c-d-blue)",
            "![b](https://img.shields.io/badge/a-(x-00796B)",
            "![b](https://img.shields.io/badge/a-(x-00796B.svg)",
            "![b](https://img.shields.io/badge/a-b-blue?color=00796B/)",
            "![b](https://img.shields.io/badge/a-b-00796B.svg/extra)",
            "![b](https://img.shields.io/badge/a-b-00796B.svg/extra?style=flat)",
            "![b](https://img.shields.io/badge/a-b-00796B.svg%2fextra)",
            "![b](https://img.shields.io/badge/a-b-00796B.svg%2ffoo-bar)",
            "![b](https://img.shields.io/badge%2fa-b-00796B.svg%2fextra)",
            "![b](https://img.shields.io/endpoint?"
            + "&".join(["url=https://img.shields.io/badge/0-0-005596"] * 65)
            + "&url=https://img.shields.io/badge/bad-b-00796B)",
            "![b](https://img.shields.io/endpoint?"
            + "&".join(f"url=https://img.shields.io/badge/n{i}-0-005596" for i in range(66))
            + ")",
        ]
        for sn in bad_snippets:
            with self.subTest(bad=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

        ok_snippets = [
            "![b](https://img.shields.io/badge/a-b-005596/)",
            "![b](https://img.shields.io/badge/a-b-005596?url=https://img.shields.io/badge/c-d-00335C)",
        ]
        for sn in ok_snippets:
            with self.subTest(ok=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertEqual(errs, [], errs)

    def test_issue8_4_html5_tab_and_newline_entities_case_sensitive(self) -> None:
        for non_entity in ("&tab;", "&TAB;", "&newline;", "&NEWLINE;"):
            self.assertIsNone(mod._TAB_ENTITY_RE.search(non_entity), non_entity)
        for valid_entity in ("&Tab;", "&NewLine;", "&#xA;", "&#Xa;", "&#xD;", "&#9;"):
            self.assertIsNotNone(mod._TAB_ENTITY_RE.search(valid_entity), valid_entity)

        td_ok, root_ok = self._copy_repo()
        self.addCleanup(td_ok.cleanup)
        self._mutate(root_ok, "profile/README.md", lambda s: s + "\n![b](https://img.shields.io/badge/a-b-00&tab;796B)\n")
        self.assertEqual(mod.check_repo(root_ok), [])

        for sn in (
            "![b](https://img.shields.io/badge/a-b-00&Tab;796B)",
            "![b](https://img.shields.io/badge/a-b-00&#Xa;796B)",
        ):
            with self.subTest(sn=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

    def test_issue8_5_preexisting_inline_html_zwsp_css_comment_root_and_named_colors(self) -> None:
        for sn in (
            "Chaos<span></span>Engine",
            "Chaos&#x200b;Engine",
            "Chaos<span>&#x200b;</span>Engine",
            "Chaos&#x2061;Engine",
            "Chaos&InvisibleTimes;Engine",
            "Chaos&#x2063;Engine",
            "Chaos&#x061c;Engine",
            "foo/https://ChaosEngine",
            '<img alt="Chaos&#x200b;Engine" src="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg">',
        ):
            with self.subTest(pascal=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("ChaosEngine" in e for e in errs), errs)

        for ok_blk in (
            "<p>Chaos</p><p>Engine</p>",
            "<center>Chaos</center><center>Engine</center>",
        ):
            with self.subTest(ok_blk=ok_blk), self._temp_repo() as root_blk:
                self._mutate(root_blk, "profile/README.md", lambda s, x=ok_blk: s + f"\n{x}\n")
                errs_blk = mod.check_repo(root_blk)
                self.assertEqual(errs_blk, [])

        for css_ok in (
            ":root/*x*/-extra { --caliber-font-mono: 'IBM Plex Mono', monospace; }",
            ":root .child { --caliber-font-mono: 'IBM Plex Mono', monospace; }",
        ):
            with self.subTest(css_ok=css_ok), self._temp_repo() as root:
                self._mutate(root, "profile/assets/fonts/caliber-duo.css", lambda s, c=css_ok: s + f"\n{c}\n")
                errs = mod.check_repo(root)
                self.assertEqual(errs, [], errs)

        for css_dup in (
            ":root.dark { --caliber-font-mono: 'IBM Plex Mono', monospace; }",
            ":root/*x*/.dark { --caliber-font-mono: 'IBM Plex Mono', monospace; }",
            ":root/*x*/[data-theme='dark'] { --caliber-font-mono: 'IBM Plex Mono', monospace; }",
        ):
            with self.subTest(css_dup=css_dup), self._temp_repo() as root_dup:
                self._mutate(
                    root_dup,
                    "profile/assets/fonts/caliber-duo.css",
                    lambda s, c=css_dup: s + f"\n{c}\n",
                )
                errs_dup = mod.check_repo(root_dup)
                self.assertTrue(any("--caliber-font-mono" in e for e in errs_dup), errs_dup)

        for sn in (
            "![b](https://img.shields.io/badge/a-b-darkcyan)",
            "![b](https://img.shields.io/badge/a-b-blue?color=darkcyan)",
            "![b](https://img.shields.io/badge/a-b-crimson)",
            "![b](https://img.shields.io/badge/a-b-blue?color=cyan)",
            "![b](https://img.shields.io/badge/a-b-firebrick)",
            "![b](https://img.shields.io/badge/a-b-blue?color=aquamarine)",
        ):
            with self.subTest(named=sn), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, x=sn: s + f"\n{x}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("shields badge" in e for e in errs), errs)

    # --- Issue #14: Caliber v2.1 parity (Chaos VR naming, strict palette, lockup SHA-256 & brain parity) ---
    def test_caliber_v21_chaos_vr_title_case_and_pascal_case_enforced(self) -> None:
        for repl in ("VR Suite", "Chaos VRoom", '<img alt="Chaos VR" src="https://example.com/a.png">'):
            with self.subTest(repl=repl), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, r=repl: s.replace("Chaos VR", r))
                errs = mod.check_repo(root)
                self.assertTrue(any("Chaos VR" in e for e in errs), errs)

        for bad in ("ChaosVR", "Chaos&#x56;R", "Chaos<span></span>VR", "AutomaTest"):
            with self.subTest(bad=bad), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, b=bad: s + f"\n{b}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("legacy PascalCase" in e for e in errs), errs)

        for bad_html in ('<span style="color:#C4162A">SHAFT</span>', '<span style="color:#526378">SHAFT</span>'):
            with self.subTest(bad_html=bad_html), self._temp_repo() as root:
                self._mutate(root, "profile/README.md", lambda s, h=bad_html: s + f"\n{h}\n")
                errs = mod.check_repo(root)
                self.assertTrue(any("banned hex" in e for e in errs), errs)

    def test_caliber_v21_manifest_canonical_names_and_policy_enforced(self) -> None:
        with self._temp_repo() as root:
            mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
            data = json.loads(mp.read_text(encoding="utf-8"))
            del data["namingAndCasingRule"]["canonicalNames"]["chaos-vr"]
            mp.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("canonicalNames" in e for e in errs), errs)

        with self._temp_repo() as root:
            mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
            data = json.loads(mp.read_text(encoding="utf-8"))
            data["namingAndCasingRule"]["canonicalNames"]["chaos-vr"] = "ChaosVR"
            mp.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("canonicalNames" in e for e in errs), errs)

        with self._temp_repo() as root:
            mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
            data = json.loads(mp.read_text(encoding="utf-8"))
            data["namingAndCasingRule"]["policy"] = "camelCase"
            mp.write_text(json.dumps(data), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("namingAndCasingRule.policy" in e for e in errs), errs)

        for bad_rule in (None, "invalid", []):
            with self.subTest(bad_rule=bad_rule), self._temp_repo() as root:
                mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
                data = json.loads(mp.read_text(encoding="utf-8"))
                if bad_rule is None:
                    del data["namingAndCasingRule"]
                else:
                    data["namingAndCasingRule"] = bad_rule
                mp.write_text(json.dumps(data), encoding="utf-8")
                errs = mod.check_repo(root)
                self.assertTrue(any("namingAndCasingRule must be an object" in e for e in errs), errs)

    def test_caliber_v21_strict_palette_named_colors_and_lockup_sha256_enforced(self) -> None:
        for svg_rel, bad_hex in (
            ("profile/assets/shaft-lockup-light.svg", "#3C8527"),
            ("profile/assets/shaft-lockup-dark.svg", "#FF00FF"),
            ("profile/assets/automatest-lockup-light.svg", "#3C8527"),
            ("profile/assets/automatest-lockup-dark.svg", "#3C8527"),
        ):
            with self.subTest(svg=svg_rel, bad_hex=bad_hex), self._temp_repo() as root:
                self._mutate(root, svg_rel, lambda s, h=bad_hex: s.replace('fill="#005596"', f'fill="{h}"', 1))
                errs = mod.check_repo(root)
                self.assertTrue(any("off-palette hex" in e for e in errs), errs)

        for named in ("crimson", "teal", "red", "black"):
            with self.subTest(named=named), self._temp_repo() as root:
                self._mutate(
                    root,
                    "profile/assets/shaft-lockup-light.svg",
                    lambda s, c=named: s.replace('fill="#005596"', f'fill="{c}"', 1),
                )
                errs = mod.check_repo(root)
                self.assertTrue(any("named/unrecognized color" in e for e in errs), errs)

        with self._temp_repo() as root:
            self._mutate(root, "profile/assets/shaft-lockup-light.svg", lambda s: s + "\n")
            errs = mod.check_repo(root)
            self.assertTrue(any("lockup sha256" in e for e in errs), errs)

    def test_caliber_v21_brain_parity_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing_dir = Path(td) / "does-not-exist"
            self.assertTrue(any("missing directory" in e for e in mod.check_brain_parity(REPO_ROOT, missing_dir)))

            brain = Path(td) / "brain"
            shutil.copytree(REPO_ROOT / "profile/assets/fonts", brain / "brand/caliber-v2/fonts")
            lockups = brain / "brand/caliber-v2/lockups"
            lockups.mkdir(parents=True)
            for fname in mod.WIDE_LOCKUPS:
                shutil.copy2(REPO_ROOT / "profile/assets" / fname, lockups / fname)
            spec_path = brain / "brand/automatest/caliber-v2.json"
            spec_path.parent.mkdir(parents=True)
            base_spec = {
                "color_partition_law": {
                    "shaft_forbidden_hexes": ["#C4162A", "#526378"],
                    "automatest_forbidden_hexes": ["#526378", "#474747"],
                    "legacy_forbidden_hexes": sorted(mod.BANNED_LEGACY_HEXES),
                }
            }
            spec_path.write_text(json.dumps(base_spec), encoding="utf-8")
            self.assertEqual(mod.check_brain_parity(REPO_ROOT, brain), [])

            # Simultaneous lockup/font drift + caliber-v2.json drift must report BOTH (no early-return masking)
            (lockups / "shaft-lockup-dark.svg").write_text("drift", encoding="utf-8")
            spec_both = {
                "color_partition_law": {
                    "shaft_forbidden_hexes": ["#526378"],
                    "automatest_forbidden_hexes": ["#526378"],
                    "legacy_forbidden_hexes": sorted(mod.BANNED_LEGACY_HEXES) + ["#ABCDEF"],
                }
            }
            spec_path.write_text(json.dumps(spec_both), encoding="utf-8")
            errs_both = mod.check_brain_parity(REPO_ROOT, brain)
            self.assertTrue(any("shaft-lockup-dark.svg" in e for e in errs_both), errs_both)
            self.assertTrue(any("shaft_forbidden_hexes" in e for e in errs_both), errs_both)
            self.assertTrue(any("automatest_forbidden_hexes" in e for e in errs_both), errs_both)
            self.assertTrue(any("#ABCDEF" in e for e in errs_both), errs_both)
            shutil.copy2(REPO_ROOT / "profile/assets/shaft-lockup-dark.svg", lockups / "shaft-lockup-dark.svg")
            spec_path.write_text(json.dumps(base_spec), encoding="utf-8")

            # Font manifest, CSS, WOFF2, and TTF drift detected
            for font_file in (
                "caliber-duo-font-manifest.json",
                "caliber-duo.css",
                "CaliberDisplay-Bold.woff2",
                "CaliberDisplay-Bold.ttf",
            ):
                with self.subTest(font_file=font_file):
                    fp = brain / "brand/caliber-v2/fonts" / font_file
                    fp.write_bytes(b"corrupted")
                    errs_f = mod.check_brain_parity(REPO_ROOT, brain)
                    self.assertTrue(any(font_file in e for e in errs_f), errs_f)
                    shutil.copy2(REPO_ROOT / "profile/assets/fonts" / font_file, fp)

            # Malformed / missing caliber-v2.json and invalid schema handled cleanly
            spec_path.write_text("{not-json", encoding="utf-8")
            self.assertTrue(any("unreadable" in e for e in mod.check_brain_parity(REPO_ROOT, brain)))
            spec_path.write_text(json.dumps({"color_partition_law": "bad"}), encoding="utf-8")
            self.assertTrue(any("missing color_partition_law" in e for e in mod.check_brain_parity(REPO_ROOT, brain)))
            spec_path.write_text(json.dumps({"color_partition_law": {"shaft_forbidden_hexes": "bad"}}), encoding="utf-8")
            self.assertTrue(any("must be a list" in e for e in mod.check_brain_parity(REPO_ROOT, brain)))
            spec_path.unlink()
            self.assertTrue(any("caliber-v2.json" in e for e in mod.check_brain_parity(REPO_ROOT, brain)))

    def test_temp_repo_cleans_up_on_exception_in_subtest(self) -> None:
        captured: list[Path] = []
        subtest_case = self

        class _Probe(unittest.TestCase):
            def runTest(self) -> None:
                with self.subTest(case="boom"), subtest_case._temp_repo() as root:
                    captured.append(root)
                    self.assertTrue(root.exists())
                    self.fail("boom")

        result = unittest.TestResult()
        _Probe().run(result)
        self.assertEqual(result.errors, [])
        self.assertEqual(len(result.failures), 1)
        self.assertIn("boom", result.failures[0][1])
        self.assertEqual(len(captured), 1)
        self.assertFalse(captured[0].parent.exists())

    # --- Issue #19: 33-hex blocklist (#E11D48), strict SHAFT partition, Zero-CLS #gh-*-mode-only & CLI E2E ---
    def test_issue19_33_hex_blocklist_and_e11d48_and_shaft_partition_enforced(self) -> None:
        self.assertEqual(len(mod.BANNED_LEGACY_HEXES), 33)
        self.assertIn("#E11D48", mod.BANNED_LEGACY_HEXES)

        for svg_rel in (
            "profile/assets/shaft-lockup-light.svg",
            "profile/assets/shaft-lockup-dark.svg",
            "profile/assets/automatest-lockup-light.svg",
        ):
            with self.subTest(svg=svg_rel), self._temp_repo() as root:
                self._mutate(root, svg_rel, lambda s: s.replace('fill="#005596"', 'fill="#E11D48"', 1))
                errs = mod.check_repo(root)
                self.assertTrue(any("#E11D48" in e and "banned legacy hex" in e for e in errs), errs)

        with self._temp_repo() as root:
            self._mutate(root, "profile/assets/fonts/caliber-duo.css", lambda s: s + "\n:root { --bad: #E11D48; }\n")
            errs = mod.check_repo(root)
            self.assertTrue(any("#E11D48" in e for e in errs), errs)

        for svg_rel in ("profile/assets/shaft-lockup-light.svg", "profile/assets/shaft-lockup-dark.svg"):
            for bad_hex in ("#C4162A", "#526378"):
                with self.subTest(svg=svg_rel, bad_hex=bad_hex), self._temp_repo() as root:
                    self._mutate(root, svg_rel, lambda s, hx=bad_hex: s.replace('fill="#005596"', f'fill="{hx}"', 1))
                    errs = mod.check_repo(root)
                    self.assertTrue(any("shaft SVG must not contain" in e and bad_hex in e for e in errs), errs)

        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/assets/shaft-lockup-light.svg",
                lambda s: s.replace('data-geometry="caliber-v1"', 'data-geometry="legacy"'),
            )
            errs = mod.check_repo(root)
            self.assertTrue(any('data-geometry="caliber-v1"' in e for e in errs), errs)

    def test_issue19_all_8_caliber_duo_font_sha256_digests_verified(self) -> None:
        all_8_fonts = list(mod.CALIBER_FONTS_EXPECTED) + list(mod.CALIBER_TTFS_EXPECTED)
        self.assertEqual(len(all_8_fonts), 8)
        for fname in all_8_fonts:
            with self.subTest(font=fname), self._temp_repo() as root:
                fp = root / "profile/assets/fonts" / fname
                raw = bytearray(fp.read_bytes())
                raw[-1] ^= 0xFF
                fp.write_bytes(bytes(raw))
                errs = mod.check_repo(root)
                self.assertTrue(any(fname in e and "sha256" in e for e in errs), errs)

    def test_issue19_gh_mode_only_zero_cls_dual_theme_gate(self) -> None:
        # Missing width/height on #gh-light-mode-only lockup
        with self._temp_repo() as root:
            self._mutate(root, "profile/README.md", lambda s: s.replace(' width="323" height="72"', "", 1))
            errs = mod.check_repo(root)
            self.assertTrue(any("Zero-CLS <img>" in e and "width/height" in e for e in errs), errs)

        # Aspect ratio distortion on #gh-light-mode-only lockup
        with self._temp_repo() as root:
            self._mutate(root, "profile/README.md", lambda s: s.replace('width="323" height="72"', 'width="323" height="200"', 1))
            errs = mod.check_repo(root)
            self.assertTrue(any("Zero-CLS <img>" in e and "ratio" in e for e in errs), errs)

        # Theme-switch CLS: light and dark dimensions differ (even with valid aspect ratio)
        with self._temp_repo() as root:
            self._mutate(root, "profile/README.md", lambda s: s.replace('width="323" height="72"', 'width="449" height="100"', 1))
            errs = mod.check_repo(root)
            self.assertTrue(any("light/dark dimension mismatch" in e for e in errs), errs)

        # Cross-wired fragment: light asset tagged #gh-dark-mode-only
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace("shaft-lockup-light.svg#gh-light-mode-only", "shaft-lockup-light.svg#gh-dark-mode-only"),
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("must use fragment #gh-light-mode-only" in e for e in errs), errs)

        # Mismatched enclosing <a href> fragment vs <img> fragment
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace("https://github.com/AutomatestHQ/shaft#gh-light-mode-only", "https://github.com/AutomatestHQ/shaft#gh-dark-mode-only"),
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("enclosing <a>" in e and "#gh-light-mode-only" in e for e in errs), errs)

        # Missing dark variant of dual-theme hero GIF pair
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace(
                    '<a href="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-dark.gif#gh-dark-mode-only"><img src="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-dark.gif#gh-dark-mode-only" alt="SHAFT HQ redirect hub demo" width="820" height="461"></a>',
                    "",
                ),
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("hero.gif" in e and "missing dark variant" in e for e in errs), errs)

        # Missing SHAFT dual-theme lockup pair completely
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: "\n".join(line for line in s.splitlines() if "shaft-lockup-" not in line) + "\n",
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("missing dual-theme SHAFT Engine lockup pair" in e for e in errs), errs)

        # Missing alt attribute on Zero-CLS <img>
        with self._temp_repo() as root:
            self._mutate(root, "profile/README.md", lambda s: s.replace('alt="SHAFT Engine"', 'alt=""', 1))
            errs = mod.check_repo(root)
            self.assertTrue(any("non-empty alt" in e for e in errs), errs)

    def test_issue19_cli_e2e_deterministic_exit_codes(self) -> None:
        ok_res = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(REPO_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertIn("BRAND_ASSETS_PASS", ok_res.stdout)

        negative_cases = [
            (
                "injected_e11d48",
                "profile/assets/shaft-lockup-light.svg",
                lambda s: s.replace('fill="#005596"', 'fill="#E11D48"', 1),
                "#E11D48",
            ),
            (
                "injected_c4162a_in_shaft_svg",
                "profile/assets/shaft-lockup-dark.svg",
                lambda s: s.replace('fill="#005596"', 'fill="#C4162A"', 1),
                "#C4162A",
            ),
            (
                "missing_zero_cls_width_height",
                "profile/README.md",
                lambda s: s.replace(' width="323" height="72"', "", 1),
                "width/height",
            ),
        ]
        for case_name, rel_path, mutator, expected_needle in negative_cases:
            with self.subTest(case=case_name), self._temp_repo() as root:
                self._mutate(root, rel_path, mutator)
                fail_res = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), "--root", str(root)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(fail_res.returncode, 1, fail_res.stdout)
                self.assertIn("BRAND_ASSETS_FAIL", fail_res.stderr)
                self.assertIn(expected_needle, fail_res.stderr)

    def test_adv_review_font_plus_manifest_tampering_and_zero_cls_bypasses(self) -> None:
        import hashlib

        # P1-1: simultaneous font + manifest tampering still caught by code-level SHA-256 pin
        with self._temp_repo() as root:
            fp = root / "profile/assets/fonts/CaliberDisplay-Bold.woff2"
            raw = bytearray(fp.read_bytes())
            raw[-1] ^= 0xFF
            tampered = bytes(raw)
            fp.write_bytes(tampered)
            mp = root / "profile/assets/fonts/caliber-duo-font-manifest.json"
            mdata = json.loads(mp.read_text(encoding="utf-8"))
            mdata["fonts"][0]["woff2"]["sha256"] = hashlib.sha256(tampered).hexdigest()
            mp.write_text(json.dumps(mdata), encoding="utf-8")
            errs = mod.check_repo(root)
            self.assertTrue(any("canonical pin" in e for e in errs), errs)

        # P2-9: malformed IPv6 URL returns clean error instead of ValueError crash
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s + '\n<img src="https://[bad#gh-light-mode-only" alt="x" width="10" height="10">\n',
            )
            errs = mod.check_repo(root)
            self.assertTrue(any("malformed <img> src" in e for e in errs), errs)

        # P2-11: standalone srcset aspect ratio bypass, unsafe href scheme, cross-wired <a> target, Markdown ![]()
        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace(
                    'alt="SHAFT Engine" width="323" height="72"',
                    'alt="SHAFT Engine" srcset="https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/automatest-lockup-light.svg 2x" width="323" height="72"',
                    1,
                ),
            )
            self.assertTrue(any("ratio" in e for e in mod.check_repo(root)))

        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace(
                    'href="https://github.com/AutomatestHQ/shaft#gh-light-mode-only"',
                    'href="javascript:alert(1)#gh-light-mode-only"',
                    1,
                ),
            )
            self.assertTrue(any("unsafe href scheme" in e for e in mod.check_repo(root)))

        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s.replace(
                    'href="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-light.gif#gh-light-mode-only"',
                    'href="https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-dark.gif#gh-light-mode-only"',
                    1,
                ),
            )
            self.assertTrue(any("mismatches <img>" in e for e in mod.check_repo(root)))

        with self._temp_repo() as root:
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s + "\n![bad](https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-light.gif)\n",
            )
            self.assertTrue(any("Markdown image syntax" in e for e in mod.check_repo(root)))

        # Immutable central hero URL matcher rejects mutable refs and traversal
        self.assertEqual(
            mod._extract_svg_name_from_ref(
                "https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/shafthq-dot-github/hero-light.gif#gh-light-mode-only"
            ),
            "heroes/shafthq-dot-github/hero-light.gif",
        )
        self.assertIsNone(
            mod._extract_svg_name_from_ref(
                "https://raw.githubusercontent.com/AutomatestHQ/.github/main/profile/assets/heroes/shafthq-dot-github/hero-light.gif"
            )
        )
        self.assertIsNone(
            mod._extract_svg_name_from_ref(
                "https://raw.githubusercontent.com/AutomatestHQ/.github/81038a2463cdfbf7af0df011f43d6778f7169019/profile/assets/heroes/../hero-light.gif"
            )
        )

        # P2-12 & P2-14: <picture> missing alt, cross-wired media=, conflicting #gh-*-mode-only, unclosed <a>
        with self._temp_repo() as root:
            bad_pic = _PICTURE_FIXTURE.replace('prefers-color-scheme: dark', 'prefers-color-scheme: light')
            self._mutate(root, "profile/README.md", lambda s: s + bad_pic)
            self.assertTrue(any("prefers-color-scheme: dark" in e for e in mod.check_repo(root)))

        with self._temp_repo() as root:
            self._mutate(root, "profile/README.md", lambda s: s + '\n<a href="https://example.com">unclosed\n')
            self.assertTrue(any("unclosed <a>" in e for e in mod.check_repo(root)))

        # P2-13: nested GIF in subdirectory gets Zero-CLS ratio enforcement
        with self._temp_repo() as root:
            sub_dir = root / "profile/assets/sub"
            sub_dir.mkdir(parents=True)
            minimal_gif = b"GIF89a" + (960).to_bytes(2, "little") + (540).to_bytes(2, "little")
            (sub_dir / "nested-light.gif").write_bytes(minimal_gif)
            (sub_dir / "nested-dark.gif").write_bytes(minimal_gif)
            self._mutate(
                root,
                "profile/README.md",
                lambda s: s
                + '\n<img src="profile/assets/sub/nested-light.gif#gh-light-mode-only" alt="ok" width="100" height="100">'
                + '<img src="profile/assets/sub/nested-dark.gif#gh-dark-mode-only" alt="ok" width="100" height="100">\n',
            )
            self.assertTrue(any("sub/nested-light.gif" in e and "ratio" in e for e in mod.check_repo(root)))


if __name__ == "__main__":
    unittest.main()
