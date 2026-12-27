#!/usr/bin/env python3
"""Validate ShaftHQ/.github Caliber Duo v1.0.0 lockups, fonts, and profile README contracts."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# 33 canonical banned legacy hexes (mirrors AutomatestHQ/.github & automatest-brain).
BANNED_LEGACY_HEXES = frozenset({
    "#06080D", "#10141C", "#161C28", "#F2F7FF", "#FF3B4D", "#2F7DFF", "#61D4FF", "#1B5FD6",
    "#0A6FBF", "#0060A8", "#006EC0", "#0162AB", "#00E5FF", "#474747", "#484848", "#083344",
    "#06B6D4", "#0B1220", "#07111F", "#102A31", "#00263F", "#AF0505", "#FFB547", "#FFC46B",
    "#7FD8C4", "#4CC2FF", "#8CC8FF", "#7CC4FA", "#F5FDFF", "#DFF5F4", "#0EA5E9", "#14B8A6",
    "#E11D48",
})
BANNED_BADGE_HEXES = frozenset({hx.lstrip("#") for hx in BANNED_LEGACY_HEXES} | {"00796B", "526378"})

WIDE_LOCKUP_H = 240.0
WIDE_LOCKUPS: dict[str, tuple[str, str]] = {
    "shaft-lockup-light.svg": ("shaft", "SHAFT Engine"),
    "shaft-lockup-dark.svg": ("shaft", "SHAFT Engine"),
    "automatest-lockup-light.svg": ("automatest", "Automatest"),
    "automatest-lockup-dark.svg": ("automatest", "Automatest"),
}
CALIBER_FONTS_EXPECTED: tuple[str, ...] = (
    "CaliberDisplay-Bold.woff2",
    "CaliberDisplay-SemiBold.woff2",
    "CaliberText-Medium.woff2",
    "CaliberText-Regular.woff2",
)
CALIBER_TTFS_EXPECTED: tuple[str, ...] = (
    "CaliberDisplay-Bold.ttf",
    "CaliberDisplay-SemiBold.ttf",
    "CaliberText-Medium.ttf",
    "CaliberText-Regular.ttf",
)
REQUIRED_TITLE_CASE: tuple[str, ...] = (
    "SHAFT Engine",
    "Automatest",
    "Chaos Engine",
    "Chaos Terminal",
    "Chaos Control",
    "Chaos Cut",
    "Chaos Hub",
)
FORBIDDEN_PASCAL_CASE: tuple[str, ...] = (
    "ChaosEngine",
    "ChaosTerminal",
    "ChaosControl",
    "ChaosCut",
    "ChaosHub",
    "ShaftEngine",
)

_SVG_ROOT_TAG = "{http://www.w3.org/2000/svg}svg"
_SVG_FORBIDDEN_TAGS = frozenset({
    "text", "script", "foreignobject", "image", "style", "use",
    "animate", "set", "feimage", "animatetransform", "animatemotion",
    "animatecolor", "discard", "a",
})
_SVG_FORBIDDEN_URI_RE = re.compile(r"(?:javascript:|vbscript:|data:|https?:|//|\burl\s*\(|\bexpression\s*\()", re.I)
_NON_XML_PI_RE = re.compile(r"<\?(?!xml(?:\s|\?))", re.I)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_BAD_RE = re.compile(r"@import|https?:|//|data:|javascript:|expression\s*\(|\\", re.I)
_CSS_URL_RE = re.compile(r"url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s\"']+))\s*\)", re.I)
_FONT_FACE_RE = re.compile(r"@font-face\s*\{([^}]*)\}", re.I | re.S)
_NUM_RE = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_PATH_TOKEN_RE = re.compile(rf"[A-Za-z]|{_NUM_RE}")
_TF_OP_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_HEX_RE = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_SHIELDS_URL_RE = re.compile(r"https?://img\.shields\.io/(?:badge|static/v1)[^\s\"'<>)]*", re.I)
_RAW_ASSET_URL_RE = re.compile(r"https://raw\.githubusercontent\.com/ShaftHQ/\.github/([^\s\"')]+)/profile/assets/([A-Za-z0-9._-]+)")
_LOCAL_ASSET_RE = re.compile(r"(?:^|[\s(\"'=])(?:\./)?(?:profile/)?assets/([A-Za-z0-9._-]+)")
_STALE_EXT_LOCKUP_RE = re.compile(r"https://raw\.githubusercontent\.com/AutomatestHQ/shaft/[^\s\"')]*shaft-lockup-(?:light|dark)\.svg", re.I)
_MD_URL_RE = re.compile(r"https?://[^\s\"'<>)]+")

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mul(m1: Matrix, m2: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1,
    )


def _apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _finite(val: float, ctx: str) -> float:
    if not math.isfinite(val):
        raise ValueError(f"non-finite number in {ctx}: {val!r}")
    return val


def _parse_num(raw: str) -> float:
    s = raw.strip().lower()
    if s.endswith("px"):
        s = s[:-2].strip()
    return _finite(float(s), raw)


def _parse_transform(tf: str) -> Matrix:
    mat = IDENTITY
    s = (tf or "").strip()
    pos = 0
    while pos < len(s):
        m = _TF_OP_RE.match(s, pos)
        if not m:
            if s[pos:].strip():
                raise ValueError(f"unsupported transform syntax: {s!r}")
            break
        op, arg_str = m.group(1).lower(), m.group(2)
        args = [_finite(float(x), arg_str) for x in re.split(r"[\s,]+", arg_str.strip()) if x]
        if op == "translate" and len(args) in (1, 2):
            cur = (1.0, 0.0, 0.0, 1.0, args[0], args[1] if len(args) == 2 else 0.0)
        elif op == "scale" and len(args) in (1, 2):
            cur = (args[0], 0.0, 0.0, args[1] if len(args) == 2 else args[0], 0.0, 0.0)
        else:
            raise ValueError(f"unsupported transform {op!r}({arg_str})")
        mat = _mul(mat, cur)
        pos = m.end()
        while pos < len(s) and s[pos] in " \t\r\n,":
            pos += 1
    return mat


def _path_bbox(d: str, mat: Matrix) -> tuple[float, float, float, float]:
    toks = _PATH_TOKEN_RE.findall(d)
    xs: list[float] = []
    ys: list[float] = []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd == "Z":
                cx, cy = sx, sy
            elif cmd not in ("M", "L", "H", "V"):
                raise ValueError(f"non-uppercase-MLHVZ path command {cmd!r}")
            continue
        if cmd in ("M", "L") and i + 1 < len(toks):
            cx, cy = _finite(float(toks[i]), d), _finite(float(toks[i + 1]), d)
            i += 2
            if cmd == "M":
                sx, sy = cx, cy
                cmd = "L"
        elif cmd == "H":
            cx = _finite(float(toks[i]), d)
            i += 1
        elif cmd == "V":
            cy = _finite(float(toks[i]), d)
            i += 1
        else:
            raise ValueError(f"malformed path data near {tok!r}")
        px, py = _apply(mat, cx, cy)
        xs.append(px)
        ys.append(py)
    if not xs:
        raise ValueError("empty path data")
    return min(xs), min(ys), max(xs), max(ys)


def _norm_hex(raw: str) -> str:
    h = raw.lstrip("#").upper()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return f"#{h}"


def _read_contained_bytes(path: Path, root: Path, label: str) -> tuple[bytes | None, str | None]:
    try:
        if path.is_symlink() or not path.is_file():
            return None, f"{label}: missing or symlink"
        if not path.resolve().is_relative_to(root):
            return None, f"{label}: escapes repository root"
        return path.read_bytes(), None
    except OSError as exc:
        return None, f"{label}: unreadable ({exc})"


def _check_svg(label: str, raw_bytes: bytes, product: str, expected_aria: str, is_dark: bool) -> list[str]:
    errors: list[str] = []
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{label}: invalid UTF-8 ({exc})"]
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        errors.append(f"{label}: forbidden DOCTYPE/ENTITY declaration")
    if _NON_XML_PI_RE.search(text):
        errors.append(f"{label}: forbidden XML processing instruction")
    if "automa-test" in text.casefold():
        errors.append(f"{label}: forbidden legacy AUTOMA-TEST string")
    if re.search(r"\b(?:NaN|Infinity|-Infinity)\b", text, re.I):
        errors.append(f"{label}: contains NaN/Infinity literal")
    try:
        xml_root = ET.fromstring(text)
    except ET.ParseError as exc:
        return errors + [f"{label}: invalid XML ({exc})"]
    if xml_root.tag != _SVG_ROOT_TAG:
        errors.append(f"{label}: root tag {xml_root.tag!r} != {_SVG_ROOT_TAG!r}")
    if xml_root.attrib.get("data-geometry") != "caliber-v1":
        errors.append(f'{label}: missing data-geometry="caliber-v1"')
    if xml_root.attrib.get("aria-label") != expected_aria:
        errors.append(f"{label}: aria-label {xml_root.attrib.get('aria-label')!r} != {expected_aria!r}")
    try:
        canvas_w = _parse_num(xml_root.attrib.get("width", "0"))
        canvas_h = _parse_num(xml_root.attrib.get("height", "0"))
    except ValueError as exc:
        return errors + [f"{label}: invalid width/height ({exc})"]
    if canvas_h != WIDE_LOCKUP_H or canvas_w <= 0:
        errors.append(f"{label}: dimensions {canvas_w:g}x{canvas_h:g} invalid (expected height {int(WIDE_LOCKUP_H)})")
    vb_raw = (xml_root.attrib.get("viewBox") or "").strip()
    try:
        vb = [_finite(float(v), vb_raw) for v in re.split(r"[\s,]+", vb_raw) if v]
    except ValueError:
        vb = []
    if len(vb) != 4 or vb[0] != 0.0 or vb[1] != 0.0 or abs(vb[2] - canvas_w) > 0.01 or abs(vb[3] - WIDE_LOCKUP_H) > 0.01:
        errors.append(f"{label}: viewBox {vb_raw!r} != '0 0 {canvas_w:g} {int(WIDE_LOCKUP_H)}'")
    par = (xml_root.attrib.get("preserveAspectRatio") or "").strip().lower()
    if "none" in par.split():
        errors.append(f"{label}: preserveAspectRatio must not contain 'none'")

    for el in xml_root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag in _SVG_FORBIDDEN_TAGS:
            errors.append(f"{label}: forbidden SVG tag <{tag}>")
        for attr, val in el.attrib.items():
            aname = attr.rsplit("}", 1)[-1].lower()
            if aname.startswith("on") or aname in ("href", "base"):
                errors.append(f"{label}: forbidden SVG attribute {attr!r}")
            if _SVG_FORBIDDEN_URI_RE.search(val):
                errors.append(f"{label}: forbidden URI/function in attribute {attr!r}")
            for hm in _HEX_RE.finditer(val):
                hx = _norm_hex(hm.group(1))
                if hx in BANNED_LEGACY_HEXES:
                    errors.append(f"{label}: banned legacy hex {hx}")
                if product == "shaft" and hx == "#C4162A":
                    errors.append(f"{label}: shaft SVG must not contain Automatest crimson #C4162A")
        if tag == "path":
            bad = {c for c in re.findall(r"[A-Za-z]", el.attrib.get("d", "")) if c not in "MLHVZ"}
            if bad:
                errors.append(f"{label}: non-uppercase-MLHVZ path commands {sorted(bad)}")

    if len(xml_root) != 2 or any(ch.tag.rsplit("}", 1)[-1] != "g" for ch in xml_root):
        return errors + [f"{label}: expected exactly 2 <g> children (emblem + wordmark)"]
    groups = list(xml_root)
    try:
        m_tile = _parse_transform(groups[0].attrib.get("transform", ""))
        m_wm = _parse_transform(groups[1].attrib.get("transform", ""))
        tile_rects = [ch for ch in groups[0] if ch.tag.rsplit("}", 1)[-1] == "rect"]
        if not tile_rects:
            return errors + [f"{label}: missing squircle tile <rect>"]
        r = tile_rects[0]
        rx, ry = _parse_num(r.attrib.get("x", "0")), _parse_num(r.attrib.get("y", "0"))
        rw, rh = _parse_num(r.attrib.get("width", "0")), _parse_num(r.attrib.get("height", "0"))
        sw = _parse_num(r.attrib.get("stroke-width", "0"))
        r_mat = _mul(m_tile, _parse_transform(r.attrib.get("transform", "")))
        t_pts = [_apply(r_mat, rx, ry), _apply(r_mat, rx + rw, ry), _apply(r_mat, rx, ry + rh), _apply(r_mat, rx + rw, ry + rh)]
        tx0, tx1 = min(p[0] for p in t_pts), max(p[0] for p in t_pts)
        ty0, ty1 = min(p[1] for p in t_pts), max(p[1] for p in t_pts)
        tile_right = tx1 + (sw * math.hypot(r_mat[0], r_mat[2])) / 2.0
        if is_dark:
            tile_fill = _norm_hex(r.attrib.get("fill", "#000"))
            for el in xml_root.iter():
                if el.tag.rsplit("}", 1)[-1] in ("rect", "path") and _norm_hex(el.attrib.get("fill", "#000")) == "#00335C":
                    if el in list(groups[0]) and tile_fill == "#FFFFFF":
                        continue
                    errors.append(f"{label}: dark SVG uses #00335C outside white emblem tile")
        wm_paths = [ch for ch in groups[1] if ch.tag.rsplit("}", 1)[-1] == "path"]
        if not wm_paths:
            return errors + [f"{label}: missing wordmark <path>"]
        wm_left = wm_right = wm_top = wm_bot = None
        for wp in wm_paths:
            x0, y0, x1, y1 = _path_bbox(wp.attrib.get("d", ""), _mul(m_wm, _parse_transform(wp.attrib.get("transform", ""))))
            wm_left = x0 if wm_left is None else min(wm_left, x0)
            wm_right = x1 if wm_right is None else max(wm_right, x1)
            wm_top = y0 if wm_top is None else min(wm_top, y0)
            wm_bot = y1 if wm_bot is None else max(wm_bot, y1)
        assert wm_left is not None and wm_right is not None and wm_top is not None and wm_bot is not None
        gap = wm_left - tile_right
        if gap < 67.2:
            errors.append(f"{label}: optical gap={gap:.2f}px < 67.2px (0.35H)")
        if wm_right > canvas_w or wm_top < 0.0 or wm_bot > canvas_h or ty0 < 0.0 or ty1 > canvas_h or tx0 < 0.0:
            errors.append(f"{label}: geometry overflows canvas")
    except ValueError as exc:
        errors.append(f"{label}: geometry error ({exc})")
    return errors


def _check_fonts(root: Path, assets: Path) -> list[str]:
    errors: list[str] = []
    fonts_dir = assets / "fonts"
    if fonts_dir.is_symlink() or not fonts_dir.is_dir() or not fonts_dir.resolve().is_relative_to(root):
        return ["profile/assets/fonts: missing, symlink, or escapes repo root"]
    expected = set(CALIBER_FONTS_EXPECTED) | set(CALIBER_TTFS_EXPECTED) | {"caliber-duo.css", "caliber-duo-font-manifest.json"}
    extra = sorted(p.name for p in fonts_dir.iterdir() if p.name not in expected)
    if extra:
        errors.append(f"profile/assets/fonts: unexpected extra files {extra}")
    manifest_raw, m_err = _read_contained_bytes(fonts_dir / "caliber-duo-font-manifest.json", root, "profile/assets/fonts/caliber-duo-font-manifest.json")
    if m_err is not None or manifest_raw is None:
        return errors + [m_err or "profile/assets/fonts/caliber-duo-font-manifest.json: missing"]
    try:
        manifest = json.loads(manifest_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return errors + [f"profile/assets/fonts/caliber-duo-font-manifest.json: unreadable ({exc})"]
    if isinstance(manifest, dict) and "pendingUpstream" in manifest:
        errors.append("profile/assets/fonts/caliber-duo-font-manifest.json: unexpected pendingUpstream section after full v1.0.0 sync")
    by_file: dict[str, dict[str, object]] = {}
    ttfs_by_file: dict[str, dict[str, object]] = {}
    for entry in (manifest.get("fonts") or []) if isinstance(manifest, dict) else []:
        if isinstance(entry, dict) and isinstance(entry.get("woff2"), dict):
            wf = entry["woff2"].get("file")
            if isinstance(wf, str):
                if wf in by_file:
                    errors.append(f"profile/assets/fonts/caliber-duo-font-manifest.json: duplicate entry for {wf}")
                else:
                    by_file[wf] = entry["woff2"]
        if isinstance(entry, dict) and isinstance(entry.get("ttf"), dict):
            tf = entry["ttf"].get("file")
            if isinstance(tf, str):
                if tf in ttfs_by_file:
                    errors.append(f"profile/assets/fonts/caliber-duo-font-manifest.json: duplicate entry for {tf}")
                else:
                    ttfs_by_file[tf] = entry["ttf"]
    for fname in CALIBER_FONTS_EXPECTED:
        data, f_err = _read_contained_bytes(fonts_dir / fname, root, f"profile/assets/fonts/{fname}")
        if f_err is not None or data is None:
            errors.append(f_err or f"profile/assets/fonts/{fname}: missing")
            continue
        if len(data) < 48 or data[:4] != b"wOF2":
            errors.append(f"profile/assets/fonts/{fname}: invalid WOFF2 magic/length")
            continue
        hdr_len = struct.unpack(">I", data[8:12])[0]
        if hdr_len != len(data):
            errors.append(f"profile/assets/fonts/{fname}: WOFF2 header length {hdr_len} != {len(data)}")
        meta = by_file.get(fname)
        if not meta:
            errors.append(f"profile/assets/fonts/caliber-duo-font-manifest.json: missing entry for {fname}")
            continue
        if meta.get("bytes") != len(data) or isinstance(meta.get("bytes"), bool):
            errors.append(f"profile/assets/fonts/{fname}: byte count {len(data)} != manifest {meta.get('bytes')!r}")
        got_sha = hashlib.sha256(data).hexdigest()
        if meta.get("sha256") != got_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != manifest {str(meta.get('sha256'))[:12]}")
    for fname in CALIBER_TTFS_EXPECTED:
        data, f_err = _read_contained_bytes(fonts_dir / fname, root, f"profile/assets/fonts/{fname}")
        if f_err is not None or data is None:
            errors.append(f_err or f"profile/assets/fonts/{fname}: missing")
            continue
        if len(data) < 12 or data[:4] != b"\x00\x01\x00\x00":
            errors.append(f"profile/assets/fonts/{fname}: invalid TTF sfnt magic/length")
            continue
        meta = ttfs_by_file.get(fname)
        if not meta:
            errors.append(f"profile/assets/fonts/caliber-duo-font-manifest.json: missing entry for {fname}")
            continue
        if meta.get("bytes") != len(data) or isinstance(meta.get("bytes"), bool):
            errors.append(f"profile/assets/fonts/{fname}: byte count {len(data)} != manifest {meta.get('bytes')!r}")
        got_sha = hashlib.sha256(data).hexdigest()
        if meta.get("sha256") != got_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != manifest {str(meta.get('sha256'))[:12]}")
    css_raw, c_err = _read_contained_bytes(fonts_dir / "caliber-duo.css", root, "profile/assets/fonts/caliber-duo.css")
    if c_err is not None or css_raw is None:
        errors.append(c_err or "profile/assets/fonts/caliber-duo.css: missing")
    else:
        try:
            css = _CSS_COMMENT_RE.sub("", css_raw.decode("utf-8"))
        except UnicodeDecodeError as exc:
            errors.append(f"profile/assets/fonts/caliber-duo.css: invalid UTF-8 ({exc})")
        else:
            if _CSS_BAD_RE.search(css):
                errors.append("profile/assets/fonts/caliber-duo.css: forbidden @import, external/active URI, or escape")
            if _CSS_URL_RE.search(_FONT_FACE_RE.sub("", css)):
                errors.append("profile/assets/fonts/caliber-duo.css: url() forbidden outside @font-face")
            blocks = _FONT_FACE_RE.findall(css)
            urls = [next(g for g in m.groups() if g is not None) for blk in blocks for m in _CSS_URL_RE.finditer(blk)]
            expected_urls = sorted(f"./{f}" for f in CALIBER_FONTS_EXPECTED)
            if len(blocks) != len(CALIBER_FONTS_EXPECTED) or sorted(urls) != expected_urls:
                errors.append(f"profile/assets/fonts/caliber-duo.css: @font-face urls {sorted(urls)} != {expected_urls}")
    return errors


def _check_readme(root: Path, assets: Path) -> list[str]:
    errors: list[str] = []
    readme = root / "profile" / "README.md"
    raw, err = _read_contained_bytes(readme, root, "profile/README.md")
    if err is not None or raw is None:
        return [err or "profile/README.md: missing"]
    text = raw.decode("utf-8")
    if "automa-test" in text.casefold():
        errors.append("profile/README.md: forbidden legacy AUTOMA-TEST string")
    if _STALE_EXT_LOCKUP_RE.search(text):
        errors.append("profile/README.md: stale external AutomatestHQ/shaft lockup URL")
    for hm in _HEX_RE.finditer(text):
        hx = _norm_hex(hm.group(1))
        if hx in BANNED_LEGACY_HEXES:
            errors.append(f"profile/README.md: banned legacy hex {hx}")
    for url in _SHIELDS_URL_RE.findall(text):
        for hx in BANNED_BADGE_HEXES:
            if re.search(rf"(?:-|(?:label)?color=(?:%23|#)?){re.escape(hx)}(?:[0-9a-f]{{2}})?(?:\.(?:svg|png)\b|[?&\"')\s]|$)", url, re.I):
                errors.append(f"profile/README.md: shields badge uses disallowed hex #{hx}")
    for name in REQUIRED_TITLE_CASE:
        if name not in text:
            errors.append(f"profile/README.md: missing Space-Separated Title Case name {name!r}")
    prose = _MD_URL_RE.sub("", text)
    for bad in FORBIDDEN_PASCAL_CASE:
        if bad in prose:
            errors.append(f"profile/README.md: legacy PascalCase product name {bad!r}")
    for m in _RAW_ASSET_URL_RE.finditer(text):
        ref, fname = m.group(1), m.group(2)
        if ref != "main":
            errors.append(f"profile/README.md: raw asset URL uses non-main ref {ref!r} for {fname}")
        if not (assets / fname).is_file():
            errors.append(f"profile/README.md: broken raw asset reference {fname}")
    for m in _LOCAL_ASSET_RE.finditer(_MD_URL_RE.sub("", text)):
        fname = m.group(1)
        if not (assets / fname).is_file():
            errors.append(f"profile/README.md: broken local asset reference {fname}")
    return errors


def check_repo(root: Path) -> list[str]:
    assets = root / "profile" / "assets"
    if assets.is_symlink() or not assets.is_dir() or not assets.resolve().is_relative_to(root):
        return ["profile/assets: missing, symlink, or escapes repo root"]
    errors: list[str] = []
    found_svgs = sorted(p.name for p in assets.iterdir() if p.suffix.lower() == ".svg")
    if found_svgs != sorted(WIDE_LOCKUPS):
        errors.append(f"profile/assets: SVG set {found_svgs} != {sorted(WIDE_LOCKUPS)}")
    for fname, (product, aria) in sorted(WIDE_LOCKUPS.items()):
        raw, err = _read_contained_bytes(assets / fname, root, f"profile/assets/{fname}")
        if err is not None or raw is None:
            errors.append(err or f"profile/assets/{fname}: missing")
            continue
        errors.extend(_check_svg(f"profile/assets/{fname}", raw, product, aria, "dark" in fname))
    errors.extend(_check_fonts(root, assets))
    errors.extend(_check_readme(root, assets))
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = ap.parse_args()
    errors = check_repo(args.root.resolve())
    if errors:
        print(f"BRAND_ASSETS_FAIL ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("BRAND_ASSETS_PASS: Caliber Duo v1.0.0 lockups, 4-WOFF2 + 4-TTF suite, manifest/CSS & profile/README.md verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
