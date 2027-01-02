#!/usr/bin/env python3
"""Validate cross-org parity between profile/catalog.json, profile/README.md, and .github/rulesets/*.json."""
from __future__ import annotations

import argparse
import fnmatch
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

CATALOG_SCHEMA = "automatest/org-product-catalog/v1"
EXPECTED_CALIBER_BADGE_COLORS = frozenset({"#005596", "#00335C"})
EXPECTED_CALIBER_LABEL_COLOR = "#0F172A"
FORBIDDEN_MAIN_EXCLUDES = frozenset({"refs/heads/main", "~DEFAULT_BRANCH", "refs/heads/*", "*", "~ALL"})

CANONICAL_PRODUCTS: dict[str, dict[str, Any]] = {
    "shaft": {
        "name": "SHAFT Engine",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/shaft",
        "repositoryUrl": "https://github.com/AutomatestHQ/shaft",
        "docsUrl": "https://docs.automatest.org/shaft/",
        "javadocsUrl": "https://automatesthq.github.io/shaft/",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-engine": {
        "name": "Chaos Engine",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/chaos-engine",
        "repositoryUrl": "https://github.com/AutomatestHQ/chaos-engine",
        "docsUrl": "https://docs.automatest.org/chaos/",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-terminal": {
        "name": "Chaos Terminal",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/chaos-terminal",
        "repositoryUrl": "https://github.com/AutomatestHQ/chaos-terminal",
        "docsUrl": "https://docs.automatest.org/chaos/guides/chaosterminal",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-control": {
        "name": "Chaos Control",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/chaos-control",
        "repositoryUrl": "https://github.com/AutomatestHQ/chaos-control",
        "docsUrl": "https://docs.automatest.org/chaos/guides/chaos-control-fleet-mesh-and-shared-remote-ui",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-cut": {
        "name": "Chaos Cut",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/chaos-cut",
        "repositoryUrl": "https://github.com/AutomatestHQ/chaos-cut",
        "docsUrl": "https://docs.automatest.org/chaos/guides/chaoscut",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-vr": {
        "name": "Chaos VR",
        "visibility": "public",
        "canonicalRepo": "AutomatestHQ/chaos-vr",
        "repositoryUrl": "https://github.com/AutomatestHQ/chaos-vr",
        "docsUrl": "https://docs.automatest.org/chaos/vr",
        "websiteUrl": "https://www.automatest.org/",
    },
    "chaos-hub": {
        "name": "Chaos Hub",
        "visibility": "enterprise",
        "canonicalRepo": None,
        "repositoryUrl": None,
        "inquiryEmail": "mailto:info@automatest.org",
        "websiteUrl": "https://www.automatest.org/",
    },
}

FORBIDDEN_LEGACY_NAMES = (
    "AUTOMA-TEST",
    "AutomaTest",
    "ShaftEngine",
    "ChaosEngine",
    "ChaosTerminal",
    "ChaosControl",
    "ChaosCut",
    "ChaosVR",
    "ChaosHub",
)

_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_MD_AUTOLINK_RE = re.compile(r"<((?:https?|mailto):[^>\s]+)>", re.IGNORECASE)
_TABLE_BOLD_NAME_RE = re.compile(r"\*\*([^*]+)\*\*")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
_HEX6_RE = re.compile(r"^#[0-9A-F]{6}$")
_RAW_URL_RE = re.compile(r"https?://[^\s)>'\"]+", re.IGNORECASE)


def _has_parent_symlink(path: Path, root: Path) -> bool:
    cur = path
    root_res = root.resolve()
    while True:
        if cur.is_symlink():
            return True
        if cur == root or cur.resolve() == root_res or cur.parent == cur:
            return False
        cur = cur.parent


def _read_contained_text(path: Path, root: Path, label: str) -> tuple[str | None, str | None]:
    root_res = root.resolve()
    if _has_parent_symlink(path, root):
        return None, f"{label}: symlink is not allowed"
    if not path.is_file():
        return None, f"{label}: missing required file"
    if not path.resolve().is_relative_to(root_res):
        return None, f"{label}: path escapes repository root"
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{label}: unreadable UTF-8 ({exc})"


def _load_json_no_dup_keys(text: str) -> Any:
    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"duplicate JSON key {k!r}")
            obj[k] = v
        return obj

    return json.loads(text, object_pairs_hook=_hook)


def _strip_html_comments(text: str) -> tuple[str, bool]:
    out: list[str] = []
    pos = 0
    unclosed = False
    while True:
        start = text.find("<!--", pos)
        if start == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        body_start = start + 4
        if text[body_start:].startswith(">"):
            pos = body_start + 1
            continue
        if text[body_start:].startswith("->"):
            pos = body_start + 2
            continue
        end_std = text.find("-->", body_start)
        end_bang = text.find("--!>", body_start)
        if end_std == -1 and end_bang == -1:
            unclosed = True
            break
        if end_std != -1 and (end_bang == -1 or end_std < end_bang):
            pos = end_std + 3
        else:
            pos = end_bang + 4
    return "".join(out), unclosed


def _extract_md_target(raw: str) -> str:
    s = raw.strip()
    if s.startswith("<") and ">" in s:
        return s[1 : s.find(">")].strip()
    m = re.match(r'^(\S+)\s+(?:"[^"]*"|\'[^\']*\')$', s)
    return m.group(1) if m else s


def _split_table_row(row_line: str) -> list[str]:
    inner = row_line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|") and not inner.endswith(r"\|"):
        inner = inner[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(inner)
    while i < n:
        if inner[i] == "\\" and i + 1 < n and inner[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if inner[i] == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(inner[i])
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _parse_active_products_table(cleaned_readme: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Parse rows of '## Active Repositories & Unified Documentation' table in profile/README.md."""
    lines = cleaned_readme.splitlines()
    heading_idx = -1
    for i, line in enumerate(lines):
        if line.strip() == "## Active Repositories & Unified Documentation":
            heading_idx = i
            break
    if heading_idx == -1:
        return [], ["profile/README.md: missing '## Active Repositories & Unified Documentation' heading"]

    table_lines: list[str] = []
    started = False
    for line in lines[heading_idx + 1 :]:
        s = line.strip()
        if s.startswith("## "):
            break
        if s.startswith("|") and s.endswith("|"):
            started = True
            table_lines.append(s)
        elif started and not s:
            break

    if len(table_lines) < 3:
        return [], ["profile/README.md: Active Repositories table is missing header, separator, or data rows"]

    sep_cells = _split_table_row(table_lines[1])
    if len(sep_cells) != 3 or not all(_TABLE_SEP_CELL_RE.match(c) for c in sep_cells):
        return [], ["profile/README.md: Active Repositories table separator row is malformed"]

    rows: list[tuple[str, str, str]] = []
    errors: list[str] = []
    for r_idx, row_line in enumerate(table_lines[2:], start=1):
        cells = _split_table_row(row_line)
        if len(cells) != 3:
            errors.append(f"profile/README.md: table row {r_idx} has {len(cells)} columns (expected 3)")
            continue
        rows.append((cells[0], cells[1], cells[2]))
    return rows, errors


class _HtmlExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.img_srcs: list[str] = []
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        for k, v in attrs:
            kl = k.lower()
            if not v or not v.strip():
                continue
            if t == "img" and kl == "src":
                self.img_srcs.append(v.strip())
            elif t == "a" and kl == "href":
                self.hrefs.append(v.strip())

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _extract_cell_links(cell: str) -> set[str]:
    urls: set[str] = set()
    # Replace nested ![alt](img) spans so [![alt](img)](target) exposes the outer link target.
    work = cell
    while True:
        replaced, count = _MD_IMG_RE.subn("img", work)
        work = replaced
        if count == 0:
            break
    for _, raw in _MD_LINK_RE.findall(work):
        urls.add(_extract_md_target(raw))
    for raw in _MD_AUTOLINK_RE.findall(cell):
        urls.add(raw.strip())
    if "<" in cell:
        hp = _HtmlExtractor()
        hp.feed(cell)
        hp.close()
        urls.update(hp.hrefs)
    return urls


def _check_catalog_schema(catalog: Any, label: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(catalog, dict):
        return [f"{label}: root must be a JSON object"]

    if catalog.get("schema") != CATALOG_SCHEMA:
        errors.append(f"{label}: schema must be {CATALOG_SCHEMA!r}, got {catalog.get('schema')!r}")
    if catalog.get("organization") != "ShaftHQ":
        errors.append(f"{label}: organization must be 'ShaftHQ', got {catalog.get('organization')!r}")
    if catalog.get("canonicalOrganization") != "AutomatestHQ":
        errors.append(
            f"{label}: canonicalOrganization must be 'AutomatestHQ', got {catalog.get('canonicalOrganization')!r}"
        )

    pb = catalog.get("parentBrand")
    if not isinstance(pb, dict):
        errors.append(f"{label}: parentBrand must be an object")
    else:
        for k, exp in (
            ("name", "Automatest"),
            ("website", "https://www.automatest.org/"),
            ("docs", "https://docs.automatest.org/"),
            ("designSystem", "Caliber Design System v2.1"),
        ):
            if pb.get(k) != exp:
                errors.append(f"{label}: parentBrand.{k} must be {exp!r}, got {pb.get(k)!r}")

    cal = catalog.get("caliber")
    if not isinstance(cal, dict):
        errors.append(f"{label}: caliber must be an object")
    else:
        if cal.get("version") != "2.1":
            errors.append(f"{label}: caliber.version must be '2.1', got {cal.get('version')!r}")
        bcols = cal.get("badgeColors")
        if (
            not isinstance(bcols, list)
            or not all(isinstance(c, str) and _HEX6_RE.match(c) for c in bcols)
            or frozenset(bcols) != EXPECTED_CALIBER_BADGE_COLORS
        ):
            errors.append(
                f"{label}: caliber.badgeColors must match {sorted(EXPECTED_CALIBER_BADGE_COLORS)}, got {bcols!r}"
            )
        if cal.get("badgeLabelColor") != EXPECTED_CALIBER_LABEL_COLOR:
            errors.append(
                f"{label}: caliber.badgeLabelColor must be {EXPECTED_CALIBER_LABEL_COLOR!r}, got {cal.get('badgeLabelColor')!r}"
            )
        lockups = cal.get("dualThemeLockups")
        if not isinstance(lockups, dict):
            errors.append(f"{label}: caliber.dualThemeLockups must be an object")
        else:
            for theme, exp_url in (
                ("light", "https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg"),
                ("dark", "https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-dark.svg"),
            ):
                if lockups.get(theme) != exp_url:
                    errors.append(
                        f"{label}: caliber.dualThemeLockups.{theme} must be {exp_url!r}, got {lockups.get(theme)!r}"
                    )

    red = catalog.get("redirects")
    if not isinstance(red, dict):
        errors.append(f"{label}: redirects must be an object")
    else:
        if red.get("docsLegacyOrigin") != "https://shafthq.github.io/":
            errors.append(f"{label}: redirects.docsLegacyOrigin mismatch ({red.get('docsLegacyOrigin')!r})")
        if red.get("docsCanonicalOrigin") != "https://docs.automatest.org/":
            errors.append(f"{label}: redirects.docsCanonicalOrigin mismatch ({red.get('docsCanonicalOrigin')!r})")
        if red.get("expectedHttpStatus") != 301 or isinstance(red.get("expectedHttpStatus"), bool):
            errors.append(f"{label}: redirects.expectedHttpStatus must be integer 301")

    products = catalog.get("products")
    if not isinstance(products, list) or not products:
        errors.append(f"{label}: products must be a non-empty list")
        return errors

    seen_ids: set[str] = set()
    for idx, prod in enumerate(products):
        if not isinstance(prod, dict):
            errors.append(f"{label}: products[{idx}] must be an object")
            continue
        pid = prod.get("id")
        if not isinstance(pid, str) or pid not in CANONICAL_PRODUCTS:
            errors.append(f"{label}: products[{idx}].id {pid!r} is not in canonical product set")
            continue
        if pid in seen_ids:
            errors.append(f"{label}: duplicate product id {pid!r}")
            continue
        seen_ids.add(pid)
        expected = CANONICAL_PRODUCTS[pid]
        for field_name, exp_val in expected.items():
            if prod.get(field_name) != exp_val:
                errors.append(
                    f"{label}: products[{pid}].{field_name} must be {exp_val!r}, got {prod.get(field_name)!r}"
                )
        extra_keys = set(prod.keys()) - (set(expected.keys()) | {"id"})
        if extra_keys:
            errors.append(f"{label}: products[{pid}] has unexpected keys {sorted(extra_keys)}")
        if prod.get("visibility") == "public":
            durl = prod.get("docsUrl")
            if not isinstance(durl, str) or not durl.startswith("https://docs.automatest.org/") or durl == "https://docs.automatest.org/":
                errors.append(
                    f"{label}: public product {pid!r} must declare a canonical https://docs.automatest.org/<product> docsUrl, got {durl!r}"
                )

    missing_ids = sorted(set(CANONICAL_PRODUCTS.keys()) - seen_ids)
    for mid in missing_ids:
        errors.append(f"{label}: missing required canonical product {mid!r} ({CANONICAL_PRODUCTS[mid]['name']})")

    return errors


def _check_readme_catalog_alignment(catalog: dict[str, Any], readme_text: str, root: Path) -> list[str]:
    errors: list[str] = []
    cleaned_readme, unclosed = _strip_html_comments(readme_text)
    if unclosed:
        errors.append("profile/README.md: unclosed HTML comment")

    prose = _RAW_URL_RE.sub("", html.unescape(cleaned_readme))
    for bad in FORBIDDEN_LEGACY_NAMES:
        if bad.casefold() == "automa-test":
            if "automa-test" in prose.casefold():
                errors.append("profile/README.md: contains forbidden legacy brand 'AUTOMA-TEST'")
        elif bad in prose:
            errors.append(f"profile/README.md: contains legacy PascalCase brand {bad!r}")

    hp = _HtmlExtractor()
    hp.feed(cleaned_readme)
    hp.close()
    all_img_srcs = list(hp.img_srcs)
    for raw_img in _MD_IMG_RE.findall(cleaned_readme):
        all_img_srcs.append(_extract_md_target(raw_img))

    cal = catalog.get("caliber", {})
    lockups = cal.get("dualThemeLockups", {}) if isinstance(cal, dict) else {}
    light_url = str(lockups.get("light", ""))
    dark_url = str(lockups.get("dark", ""))
    if light_url and f"{light_url}#gh-light-mode-only" not in hp.img_srcs:
        errors.append(f"profile/README.md: missing light lockup <img> matching catalog {light_url!r}#gh-light-mode-only")
    if dark_url and f"{dark_url}#gh-dark-mode-only" not in hp.img_srcs:
        errors.append(f"profile/README.md: missing dark lockup <img> matching catalog {dark_url!r}#gh-dark-mode-only")

    for theme, u in (("light", light_url), ("dark", dark_url)):
        if u:
            fname = Path(urlsplit(u).path).name
            asset_file = root / "profile" / "assets" / fname
            if _has_parent_symlink(asset_file, root) or not asset_file.is_file():
                errors.append(f"profile/catalog.json: dualThemeLockups.{theme} asset {fname!r} missing on disk")

    allowed_badge_hexes = {c.lstrip("#").upper() for c in cal.get("badgeColors", []) if isinstance(c, str)}
    expected_label_hex = str(cal.get("badgeLabelColor", "")).lstrip("#").upper()
    badge_count = 0
    for src in all_img_srcs:
        try:
            sp = urlsplit(src)
        except ValueError:
            errors.append(f"profile/README.md: malformed image URL {src!r}")
            continue
        host = (sp.hostname or "").rstrip(".").lower()
        if host == "img.shields.io":
            badge_count += 1
            seg = unquote(sp.path.rstrip("/").rsplit("/", 1)[-1])
            color_tok = seg.rsplit("-", 1)[-1].split(".", 1)[0].lstrip("#").upper()
            if color_tok not in allowed_badge_hexes:
                errors.append(
                    f"profile/README.md: shields badge color {color_tok!r} not in catalog badgeColors {sorted(allowed_badge_hexes)}"
                )
            qs = parse_qs(sp.query)
            for override_param in ("color", "colorB"):
                for ov in qs.get(override_param, []):
                    norm_ov = ov.lstrip("#").upper()
                    if norm_ov not in allowed_badge_hexes:
                        errors.append(
                            f"profile/README.md: shields badge {override_param}={ov!r} not in catalog badgeColors {sorted(allowed_badge_hexes)}"
                        )
            label_colors = [v.lstrip("#").upper() for v in qs.get("labelColor", []) + qs.get("colorA", [])]
            if label_colors != [expected_label_hex]:
                errors.append(
                    f"profile/README.md: shields badge labelColor {label_colors!r} != catalog {expected_label_hex!r}"
                )
            styles = [v.lower() for v in qs.get("style", [])]
            if styles != ["flat-square"]:
                errors.append(f"profile/README.md: shields badge style {styles!r} must be ['flat-square']")
    if badge_count == 0:
        errors.append("profile/README.md: no Caliber v2.1 img.shields.io badges found")
    elif badge_count > 5:
        errors.append(f"profile/README.md: Caliber v2.1 allows at most 5 shields badges, found {badge_count}")

    red = catalog.get("redirects", {})
    if isinstance(red, dict):
        legacy_origin = str(red.get("docsLegacyOrigin", "")).rstrip("/")
        canon_origin = str(red.get("docsCanonicalOrigin", ""))
        all_readme_links = _extract_cell_links(cleaned_readme)
        if legacy_origin and not re.search(rf"{re.escape(legacy_origin)}(?:/\*?|(?![A-Za-z0-9.-]))", cleaned_readme):
            errors.append(f"profile/README.md: missing legacy redirect origin {legacy_origin!r}")
        if canon_origin and canon_origin not in all_readme_links:
            errors.append(f"profile/README.md: missing canonical redirect target link {canon_origin!r}")

    rows, table_errs = _parse_active_products_table(cleaned_readme)
    errors.extend(table_errs)
    if not rows:
        return errors

    products = catalog.get("products", [])
    by_name: dict[str, dict[str, Any]] = {
        p["name"]: p for p in products if isinstance(p, dict) and isinstance(p.get("name"), str)
    }
    seen_table_names: set[str] = set()

    for r_idx, (col_prod, col_repo, col_docs) in enumerate(rows, start=1):
        m_name = _TABLE_BOLD_NAME_RE.search(col_prod)
        if not m_name:
            errors.append(f"profile/README.md: table row {r_idx} missing bold product name")
            continue
        pname = m_name.group(1).strip()
        if pname in seen_table_names:
            errors.append(f"profile/README.md: duplicate table row for product {pname!r}")
            continue
        seen_table_names.add(pname)
        if pname not in by_name:
            errors.append(f"profile/README.md: table row product {pname!r} not declared in profile/catalog.json")
            continue

        prod = by_name[pname]
        repo_links = _extract_cell_links(col_repo)
        docs_links = _extract_cell_links(col_docs)

        if prod.get("visibility") == "public":
            exp_repo_url = prod.get("repositoryUrl")
            if repo_links != {exp_repo_url}:
                errors.append(
                    f"profile/README.md: product {pname!r} repo column links {sorted(repo_links)} != [{exp_repo_url!r}]"
                )
            exp_repo_slug = f"`{prod.get('canonicalRepo')}`"
            if exp_repo_slug not in col_repo:
                errors.append(f"profile/README.md: product {pname!r} repo column missing slug {exp_repo_slug}")
        else:
            exp_email = prod.get("inquiryEmail")
            if repo_links != {exp_email}:
                errors.append(
                    f"profile/README.md: enterprise product {pname!r} repo column links {sorted(repo_links)} != [{exp_email!r}]"
                )

        expected_docs_links = {
            prod[k]
            for k in ("docsUrl", "javadocsUrl", "websiteUrl")
            if isinstance(prod.get(k), str) and prod[k]
        }
        if docs_links != expected_docs_links:
            errors.append(
                f"profile/README.md: product {pname!r} docs column links {sorted(docs_links)} != {sorted(expected_docs_links)}"
            )

    missing_from_table = sorted(set(by_name.keys()) - seen_table_names)
    for mname in missing_from_table:
        errors.append(f"profile/README.md: catalog product {mname!r} missing from Active Repositories table")

    return errors


def _check_single_ruleset_parity(rs_path: Path, root: Path) -> list[str]:
    label = f".github/rulesets/{rs_path.name}"
    text, err = _read_contained_text(rs_path, root, label)
    if err or text is None:
        return [err or f"{label}: missing"]
    try:
        data: Any = _load_json_no_dup_keys(text)
    except ValueError as exc:
        return [f"{label}: invalid JSON ({exc})"]
    if not isinstance(data, dict):
        return [f"{label}: root must be a JSON object"]

    errors: list[str] = []
    if data.get("target") != "branch":
        errors.append(f"{label}: target must be 'branch', got {data.get('target')!r}")
    if data.get("enforcement") != "active":
        errors.append(f"{label}: enforcement must be 'active', got {data.get('enforcement')!r}")

    bypass = data.get("bypass_actors")
    if bypass not in (None, []):
        errors.append(f"{label}: bypass_actors must be absent or empty, got {bypass!r}")

    ref_name = data.get("conditions", {}).get("ref_name", {}) if isinstance(data.get("conditions"), dict) else {}
    inc = ref_name.get("include", []) if isinstance(ref_name, dict) else []
    exc = ref_name.get("exclude", []) if isinstance(ref_name, dict) else []
    if not isinstance(inc, list) or not ({"refs/heads/main", "~DEFAULT_BRANCH"} & set(inc)):
        errors.append(f"{label}: ruleset must protect default branch ('refs/heads/main' or '~DEFAULT_BRANCH')")
    if isinstance(exc, list) and any(
        isinstance(pat, str) and (pat in FORBIDDEN_MAIN_EXCLUDES or fnmatch.fnmatchcase("refs/heads/main", pat))
        for pat in exc
    ):
        errors.append(f"{label}: ruleset exclude must not exempt default branch ({exc!r})")

    rules = data.get("rules")
    if not isinstance(rules, list):
        return errors + [f"{label}: rules must be a list"]

    seen_types: set[str] = set()
    by_type: dict[str, dict[str, Any]] = {}
    for idx, r in enumerate(rules):
        if not isinstance(r, dict) or not isinstance(r.get("type"), str):
            errors.append(f"{label}: rules[{idx}] must be an object with string 'type'")
            continue
        rtype = r["type"]
        if rtype in seen_types:
            errors.append(f"{label}: duplicate rule type {rtype!r}")
            continue
        seen_types.add(rtype)
        by_type[rtype] = r

    for req_rule in ("deletion", "non_fast_forward", "required_signatures", "pull_request", "required_status_checks"):
        if req_rule not in by_type:
            errors.append(f"{label}: missing AutomatestHQ parity rule {req_rule!r}")

    pr_rule = by_type.get("pull_request")
    if isinstance(pr_rule, dict):
        params = pr_rule.get("parameters")
        if not isinstance(params, dict):
            errors.append(f"{label}: pull_request rule missing parameters object")
        else:
            if params.get("allowed_merge_methods") != ["merge"]:
                errors.append(
                    f"{label}: pull_request.parameters.allowed_merge_methods must be ['merge'], got {params.get('allowed_merge_methods')!r}"
                )
            if params.get("required_review_thread_resolution") is not True:
                errors.append(f"{label}: pull_request.parameters.required_review_thread_resolution must be true")

    rsc_rule = by_type.get("required_status_checks")
    if isinstance(rsc_rule, dict):
        params = rsc_rule.get("parameters", {})
        checks = params.get("required_status_checks", []) if isinstance(params, dict) else []
        contexts = {c.get("context") for c in checks if isinstance(c, dict)}
        if "verify-brand-assets" not in contexts:
            errors.append(f"{label}: required_status_checks must include context 'verify-brand-assets'")

    return errors


def _check_ruleset_parity(root: Path) -> list[str]:
    rs_dir = root / ".github" / "rulesets"
    if _has_parent_symlink(rs_dir, root) or not rs_dir.is_dir():
        return [".github/rulesets: missing or symlink directory"]
    json_files = sorted(p for p in rs_dir.iterdir() if p.suffix.lower() == ".json" or p.is_symlink())
    if not json_files:
        return [".github/rulesets: no *.json ruleset definitions found"]
    errors: list[str] = []
    if not any(p.name == "main-brand-assets.json" for p in json_files):
        errors.append(".github/rulesets/main-brand-assets.json: missing required canonical ruleset")
    for rs_path in json_files:
        errors.extend(_check_single_ruleset_parity(rs_path, root))
    return errors


def check_repo(root: Path) -> list[str]:
    root = root.resolve()
    errors: list[str] = []

    catalog_text, cat_err = _read_contained_text(root / "profile" / "catalog.json", root, "profile/catalog.json")
    if cat_err or catalog_text is None:
        return [cat_err or "profile/catalog.json: missing"]
    try:
        catalog: Any = _load_json_no_dup_keys(catalog_text)
    except ValueError as exc:
        return [f"profile/catalog.json: invalid JSON ({exc})"]

    errors.extend(_check_catalog_schema(catalog, "profile/catalog.json"))

    readme_text, rd_err = _read_contained_text(root / "profile" / "README.md", root, "profile/README.md")
    if rd_err or readme_text is None:
        errors.append(rd_err or "profile/README.md: missing")
    elif isinstance(catalog, dict):
        errors.extend(_check_readme_catalog_alignment(catalog, readme_text, root))

    errors.extend(_check_ruleset_parity(root))
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = ap.parse_args()
    errors = check_repo(args.root)
    if errors:
        print(f"CATALOG_PARITY_FAIL ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        "CATALOG_PARITY_PASS: profile/catalog.json, profile/README.md, Caliber v2.1 assets, and .github/rulesets/*.json are 100% aligned."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
