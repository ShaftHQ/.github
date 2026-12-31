#!/usr/bin/env python3
"""Validate ShaftHQ/.github Caliber v2.1 / Caliber Duo v1.0.0 lockups, fonts, and profile README contracts."""
from __future__ import annotations

import argparse
import colorsys
import hashlib
import html
import json
import math
import re
import struct
import sys
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

# 33 canonical banned legacy hexes (mirrors AutomatestHQ/.github & automatest-brain).
BANNED_LEGACY_HEXES = frozenset({
    "#06080D", "#10141C", "#161C28", "#F2F7FF", "#FF3B4D", "#2F7DFF", "#61D4FF", "#1B5FD6",
    "#0A6FBF", "#0060A8", "#006EC0", "#0162AB", "#00E5FF", "#474747", "#484848", "#083344",
    "#06B6D4", "#0B1220", "#07111F", "#102A31", "#00263F", "#AF0505", "#FFB547", "#FFC46B",
    "#7FD8C4", "#4CC2FF", "#8CC8FF", "#7CC4FA", "#F5FDFF", "#DFF5F4", "#0EA5E9", "#14B8A6",
    "#E11D48",
})
BANNED_BADGE_HEXES = frozenset({hx.lstrip("#") for hx in BANNED_LEGACY_HEXES} | {"00796B", "526378", "C4162A"})
BANNED_BADGE_NAMES = frozenset({
    "teal",
    "darkcyan",
    "cyan",
    "aqua",
    "turquoise",
    "darkturquoise",
    "mediumturquoise",
    "paleturquoise",
    "lightseagreen",
    "mediumaquamarine",
    "aquamarine",
    "cadetblue",
    "crimson",
    "firebrick",
})
BANNED_CSS_HEXES = BANNED_LEGACY_HEXES | frozenset({"#526378", "#C4162A"})
SHAFT_ALLOWED_SVG_HEXES = frozenset({
    "#00335C", "#005596", "#0F172A", "#64748B", "#FFFFFF",
    "#CBD5E1", "#334155", "#181D27", "#F8FAFC",
})
AUTOMATEST_ALLOWED_SVG_HEXES = SHAFT_ALLOWED_SVG_HEXES | frozenset({"#C4162A"})
ALLOWED_SVG_HEXES_BY_PRODUCT: dict[str, frozenset[str]] = {
    "shaft": SHAFT_ALLOWED_SVG_HEXES,
    "automatest": AUTOMATEST_ALLOWED_SVG_HEXES,
}

WIDE_LOCKUP_H = 240.0
WIDE_LOCKUPS: dict[str, tuple[str, str]] = {
    "shaft-lockup-light.svg": ("shaft", "SHAFT Engine"),
    "shaft-lockup-dark.svg": ("shaft", "SHAFT Engine"),
    "automatest-lockup-light.svg": ("automatest", "Automatest"),
    "automatest-lockup-dark.svg": ("automatest", "Automatest"),
}
WIDE_LOCKUP_SHA256: dict[str, str] = {
    "shaft-lockup-light.svg": "16d5f67048f94b813ba0de93fbd79231a1bf57f6b14941f6c87cd5aa7dcddcc1",
    "shaft-lockup-dark.svg": "4f185e6d8ae594f1611780a99f75f8a5bb242be0937c19ef8163c5c60eec277f",
    "automatest-lockup-light.svg": "391592bca84ac5137d9760aba8f7526f706037901b46d66d1842db01b7c2b717",
    "automatest-lockup-dark.svg": "ab0d500a43564bee8b356f97e42d5cef49416a8e669c37ac15375d37c749c8fd",
}
CANONICAL_MANIFEST_NAMES: dict[str, str] = {
    "automatest": "Automatest",
    "shaft": "SHAFT Engine",
    "chaos-engine": "Chaos Engine",
    "chaos-terminal": "Chaos Terminal",
    "chaos-control": "Chaos Control",
    "chaos-cut": "Chaos Cut",
    "chaos-hub": "Chaos Hub",
    "omg": "One More Game",
    "chaos-vr": "Chaos VR",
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
CALIBER_FONT_SHA256: dict[str, str] = {
    "CaliberDisplay-Bold.woff2": "d3b3cecc85144a915fd491552df144804591939157b4354d8febcc92c3b3ce31",
    "CaliberDisplay-Bold.ttf": "d2bb192e105cab655f994dc8d05ffd6c05692679c4cf8ea3a56c7c1ff9d10103",
    "CaliberDisplay-SemiBold.woff2": "83b6920ba5acbdad10f682b60ff8e4a8c27f4c7cea34f96962f5195db43547ec",
    "CaliberDisplay-SemiBold.ttf": "c7505163ccbb416bfc1d366fe00483146a7d4f8127d4315f1409f775fc848871",
    "CaliberText-Medium.woff2": "17bac170c7a0a3197c4520844452e5ae56e72536401a2b5cd0e386385f67b350",
    "CaliberText-Medium.ttf": "e6764964dd36e892f7decf14a3fcdc3b09761014796e950bb8c7bd76226e63d6",
    "CaliberText-Regular.woff2": "6f0f5df375a4bb02c858ca0442a0f302f4a0cb47788824372b03003c928bdbe5",
    "CaliberText-Regular.ttf": "a090ddf5f2051a67bf31ba1a3b27a580e80c64980e3b3d00f3855a20ad346891",
}
CALIBER_MANIFEST_ENTRIES: frozenset[tuple[str, int, str, str]] = frozenset({
    ("Caliber Display", 700, "CaliberDisplay-Bold.woff2", "CaliberDisplay-Bold.ttf"),
    ("Caliber Display", 600, "CaliberDisplay-SemiBold.woff2", "CaliberDisplay-SemiBold.ttf"),
    ("Caliber Text", 500, "CaliberText-Medium.woff2", "CaliberText-Medium.ttf"),
    ("Caliber Text", 400, "CaliberText-Regular.woff2", "CaliberText-Regular.ttf"),
})
CALIBER_FONT_FACE_TUPLES: frozenset[tuple[str, str, str]] = frozenset({
    ("Caliber Display", "700", "./CaliberDisplay-Bold.woff2"),
    ("Caliber Display", "600", "./CaliberDisplay-SemiBold.woff2"),
    ("Caliber Text", "500", "./CaliberText-Medium.woff2"),
    ("Caliber Text", "400", "./CaliberText-Regular.woff2"),
})
ALLOWED_MONO_FAMILIES = frozenset({
    "ibm plex mono", "ui-monospace", "sfmono-regular", "menlo", "monaco",
    "consolas", "liberation mono", "dejavu sans mono", "courier new", "courier", "monospace",
})
REQUIRED_TITLE_CASE: tuple[str, ...] = (
    "SHAFT Engine",
    "Automatest",
    "Chaos Engine",
    "Chaos Terminal",
    "Chaos Control",
    "Chaos Cut",
    "Chaos VR",
    "Chaos Hub",
)
FORBIDDEN_PASCAL_CASE: tuple[str, ...] = (
    "AutomaTest",
    "ChaosEngine",
    "ChaosTerminal",
    "ChaosControl",
    "ChaosCut",
    "ChaosVR",
    "ChaosHub",
    "ShaftEngine",
)

_SVG_ROOT_TAG = "{http://www.w3.org/2000/svg}svg"
_SVG_FORBIDDEN_TAGS = frozenset({
    "text", "script", "foreignobject", "image", "style", "use",
    "animate", "set", "feimage", "animatetransform", "animatemotion",
    "animatecolor", "discard", "a",
})
_SVG_SHAPE_TAGS = frozenset({"rect", "path", "circle", "ellipse", "polygon", "polyline", "line"})
_SVG_COLOR_ATTRS = (
    "fill", "stroke", "stop-color", "flood-color", "lighting-color",
    "color", "solid-color", "background", "background-color",
)
_SVG_ALLOWED_STYLE_PROPS = frozenset(_SVG_COLOR_ATTRS) | frozenset({
    "opacity", "fill-opacity", "stroke-opacity", "stroke-width", "fill-rule", "clip-rule",
    "display", "visibility", "width", "height", "x", "y", "cx", "cy", "r", "rx", "ry",
})
_ALLOWED_FF_PROPS = frozenset({"font-family", "font-weight", "font-style", "font-display", "src"})
_SVG_FORBIDDEN_URI_RE = re.compile(
    r"(?:javascript:|vbscript:|data:|file:|ftp:|https?:|//|\burl\s*\(|\bexpression\s*\(|\\)",
    re.I,
)
_NON_XML_PI_RE = re.compile(r"<\?(?!xml(?:\s|\?))", re.I)
_CSS_BAD_RE = re.compile(
    r"@import|https?:|//|data:|javascript:|vbscript:|file:|ftp:|expression\s*\(|\\",
    re.I,
)
_CSS_URL_RE = re.compile(r"url\s*\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s\"']+))\s*\)", re.I)
_CSS_SRC_RE = re.compile(
    r"^\s*url\s*\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s\"']+))\s*\)\s+format\s*\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s\"']+))\s*\)\s*$",
    re.I,
)
_NUM_STR = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NUM_FULL_RE = re.compile(rf"^{_NUM_STR}$")
_PATH_TOKEN_RE = re.compile(rf"[A-Za-z]|{_NUM_STR}")
_TF_OP_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_HEX_RE = re.compile(r"#([0-9a-fA-F]{3,8})(?![0-9a-fA-F])")
_FUNC_COLOR_RE = re.compile(r"\b(rgba?|hsla?)\(([^)]*)\)", re.I)
_FUNC_COLOR_HEAD_RE = re.compile(r"\b(?:rgba?|hsla?)\s*\(", re.I)
_SHIELDS_HOST_RE = re.compile(r"(?:https?:)?//(?:www\.)?img\.shields\.io\.?/", re.I)
_TAB_ENTITY_RE = re.compile(
    r"&(?:Tab;|NewLine;|#0*(?:9|10|13)(?:;|(?![0-9]))|#[xX]0*(?:9|[aAdD])(?:;|(?![0-9a-fA-F])))"
)
_BADGE_COLOR_PARAMS = frozenset({"color", "labelcolor", "colora", "colorb", "logocolor"})
_RAW_ASSET_URL_RE = re.compile(
    r"(?:https?:)?//(?:raw\.githubusercontent\.com/ShaftHQ/\.github/|raw\.github\.com/ShaftHQ/\.github/|(?:www\.)?github\.com/ShaftHQ/\.github/(?:raw|blob)/)"
    r"([^\s\"'<>)?#]+)/profile/assets/([A-Za-z0-9._/%-]+)",
    re.I,
)
_CENTRAL_HERO_URL_RE = re.compile(
    r"https://raw\.githubusercontent\.com/AutomatestHQ/\.github/([0-9a-f]{40})/profile/assets/(heroes/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.(?:gif|png|webp))",
)
_LOCAL_ASSET_RE = re.compile(
    r"(?:^|[\s(\"'=,`<])(?:(?:/+|[A-Za-z0-9._+%~-]+/+)(?:[A-Za-z0-9._+%~:-]+/+)*)?(?:profile/)?assets/([A-Za-z0-9._/%-]+)",
    re.I,
)
_STALE_EXT_LOCKUP_RE = re.compile(
    r"(?:https?:)?//(?:raw\.githubusercontent\.com/AutomatestHQ/shaft/|raw\.github\.com/AutomatestHQ/shaft/|(?:www\.)?github\.com/AutomatestHQ/shaft/(?:raw|blob)/)"
    r"[^\s\"'<>)]*shaft-lockup-(?:light|dark)\.svg",
    re.I,
)
_EXT_URL_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s(\"'=,`<]))"
    r"(?:https?:(?://|%2f%2f)|//(?:(?:[A-Za-z0-9-]+\.)+(?:[A-Za-z]{2,}|xn--[A-Za-z0-9-]{2,})|(?:\d{1,3}\.){3}\d{1,3})\.?(?::\d+)?/)"
    r"[^\s\"'<>)]*",
    re.I,
)


def _strip_invisible_format(s: str) -> str:
    return "".join(ch for ch in s if unicodedata.category(ch) != "Cf" and ch not in ("\u034f", "\u180e"))
_POS_INT_RE = re.compile(r"^[1-9]\d*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_DELIM_OPEN_TO_CLOSE = {"{": "}", "(": ")", "[": "]"}
_DELIM_CLOSE_TO_OPEN = {"}": "{", ")": "(", "]": "["}


@dataclass
class _CssBlock:
    prelude: str
    children: list["_CssBlock"] = field(default_factory=list)
    decls_raw: list[str] = field(default_factory=list)
    is_nested: bool = False


def _mul(m1: Matrix, m2: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    res = (
        a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1,
    )
    if not all(math.isfinite(x) for x in res):
        raise ValueError("non-finite transform matrix product")
    return res


def _apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    return (_finite(m[0] * x + m[2] * y + m[4], "transform x"), _finite(m[1] * x + m[3] * y + m[5], "transform y"))


def _finite(val: float, ctx: str) -> float:
    if not math.isfinite(val):
        raise ValueError(f"non-finite number in {ctx}: {val!r}")
    return val


def _parse_num(raw: str) -> float:
    s = raw.strip().lower()
    if s.endswith("px"):
        s = s[:-2].strip()
    if not _NUM_FULL_RE.match(s):
        raise ValueError(f"invalid number: {raw!r}")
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
        parts = [x for x in re.split(r"[\s,]+", arg_str.strip()) if x]
        if not parts:
            raise ValueError(f"empty transform args in {op!r}({arg_str})")
        args = [_parse_num(x) for x in parts]
        if op == "translate" and len(args) in (1, 2):
            cur = (1.0, 0.0, 0.0, 1.0, args[0], args[1] if len(args) == 2 else 0.0)
        elif op == "scale" and len(args) in (1, 2):
            sx = args[0]
            sy = args[1] if len(args) == 2 else args[0]
            if sx == 0.0 or sy == 0.0:
                raise ValueError(f"zero scale transform {op!r}({arg_str})")
            cur = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        else:
            raise ValueError(f"unsupported transform {op!r}({arg_str})")
        mat = _mul(mat, cur)
        pos = m.end()
        while pos < len(s) and s[pos] in " \t\r\n,":
            pos += 1
    if not all(math.isfinite(x) for x in mat):
        raise ValueError(f"non-finite transform matrix: {tf!r}")
    det = mat[0] * mat[3] - mat[1] * mat[2]
    if not math.isfinite(det) or abs(det) == 0.0:
        raise ValueError(f"degenerate transform matrix: {tf!r}")
    return mat


def _strip_css_comments(raw: str) -> tuple[str, list[str]]:
    """Quote-aware CSS comment stripper + strict delimiter-stack validator."""
    out: list[str] = []
    errors: list[str] = []
    stack: list[tuple[str, int]] = []
    quote: str | None = None
    quote_start = 0
    in_comment = False
    comment_start = 0
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        nxt = raw[i + 1] if i + 1 < n else ""
        if in_comment:
            if ch == "*" and nxt == "/":
                in_comment = False
                after_ch = raw[i + 2] if i + 2 < n else ""
                prev_ch = out[-1] if out else ""
                if not (after_ch in ".#[:,){};" and not (after_ch == "." and prev_ch.isdigit())):
                    out.append(" ")
                i += 2
            else:
                i += 1
            continue
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "\n":
                errors.append(f"unclosed CSS string started at offset {quote_start}")
                quote = None
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch == "/" and nxt == "*":
            in_comment = True
            comment_start = i
            i += 2
            continue
        if ch == "*" and nxt == "/":
            errors.append(f"unexpected closing CSS comment at offset {i}")
            out.append("*/")
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            quote_start = i
            out.append(ch)
            i += 1
            continue
        if ch in _DELIM_OPEN_TO_CLOSE:
            stack.append((ch, i))
        elif ch in _DELIM_CLOSE_TO_OPEN:
            if not stack or stack[-1][0] != _DELIM_CLOSE_TO_OPEN[ch]:
                errors.append(f"unmatched/mismatched CSS delimiter {ch!r} at offset {i}")
            else:
                stack.pop()
        out.append(ch)
        i += 1
    if in_comment:
        errors.append(f"unclosed CSS comment started at offset {comment_start}")
    if quote is not None:
        errors.append(f"unclosed CSS string started at offset {quote_start}")
    if stack:
        ch, pos = stack[-1]
        errors.append(f"unclosed CSS delimiter {ch!r} started at offset {pos}")
    return "".join(out), errors


def _parse_css_tree(css: str) -> tuple[list[_CssBlock], list[str]]:
    """Iterative delimiter-stack CSS block parser with no depth clamping."""
    roots: list[_CssBlock] = []
    block_stack: list[_CssBlock] = []
    errors: list[str] = []
    paren_stack: list[str] = []
    quote: str | None = None
    buf: list[str] = []
    i = 0
    n = len(css)
    while i < n:
        ch = css[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(css[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in ("(", "["):
            paren_stack.append(ch)
            buf.append(ch)
            i += 1
            continue
        if ch in (")", "]"):
            if paren_stack:
                paren_stack.pop()
            buf.append(ch)
            i += 1
            continue
        if not paren_stack and ch == "{":
            prelude = "".join(buf).strip()
            buf = []
            if not prelude:
                errors.append(f"empty CSS prelude before '{{' at offset {i}")
            blk = _CssBlock(prelude=prelude, is_nested=bool(block_stack))
            if block_stack:
                block_stack[-1].children.append(blk)
            else:
                roots.append(blk)
            block_stack.append(blk)
            i += 1
            continue
        if not paren_stack and ch == "}":
            tail = "".join(buf).strip()
            buf = []
            if not block_stack:
                errors.append(f"unexpected '}}' at offset {i}")
                i += 1
                continue
            cur = block_stack.pop()
            if tail:
                cur.decls_raw.append(tail)
            i += 1
            continue
        if not paren_stack and ch == ";":
            stmt = "".join(buf).strip()
            buf = []
            if block_stack:
                if stmt:
                    block_stack[-1].decls_raw.append(stmt)
            elif stmt:
                errors.append(f"unexpected top-level CSS statement: {stmt!r}")
            i += 1
            continue
        buf.append(ch)
        i += 1
    rem = "".join(buf).strip()
    if rem:
        errors.append(f"trailing CSS content outside block: {rem!r}")
    if block_stack:
        errors.append("unclosed CSS block")
    return roots, errors


def _split_top_level(raw: str, sep: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    stack: list[str] = []
    quote: str | None = None
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(raw[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in _DELIM_OPEN_TO_CLOSE:
            stack.append(ch)
            buf.append(ch)
        elif ch in _DELIM_CLOSE_TO_OPEN:
            if stack:
                stack.pop()
            buf.append(ch)
        elif ch == sep and not stack:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf).strip())
    return parts


def _split_decl(decl: str) -> tuple[str, str] | None:
    parts = _split_top_level(decl, ":")
    if len(parts) < 2:
        return None
    prop = parts[0].strip()
    val = ":".join(parts[1:]).strip()
    if not prop or not val:
        return None
    return prop, val


def _unquote_css_str(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] not in inner:
            return inner
    return s


def _parse_style(style: str) -> tuple[dict[str, str], list[tuple[str, str]], list[str]]:
    out: dict[str, str] = {}
    pairs: list[tuple[str, str]] = []
    stripped, errs = _strip_css_comments(style or "")
    for item in _split_top_level(stripped, ";"):
        if not item:
            continue
        parsed = _split_decl(item)
        if parsed is None:
            errs.append(f"malformed style declaration {item!r}")
            continue
        k, v = parsed[0].lower(), parsed[1]
        if "!" in v:
            errs.append(f"forbidden '!' modifier in style declaration {item!r}")
        if k in out:
            errs.append(f"duplicate style property {k!r}")
        out[k] = v
        pairs.append((k, v))
    return out, pairs, errs


def _normalize_colors_with_alpha(val: str) -> tuple[list[tuple[str, float]], list[str]]:
    """Return ([(#RRGGBB, alpha 0..1), ...], syntax errors)."""
    found: list[tuple[str, float]] = []
    errors: list[str] = []
    v = (val or "").strip()
    if not v or v.lower() in ("none", "transparent", "currentcolor", "inherit"):
        return found, errors
    for m in _HEX_RE.finditer(v):
        h = m.group(1).upper()
        if len(h) in (3, 4):
            alpha = int(h[3] * 2, 16) / 255.0 if len(h) == 4 else 1.0
            found.append((f"#{''.join(ch * 2 for ch in h[:3])}", alpha))
        elif len(h) in (6, 8):
            alpha = int(h[6:8], 16) / 255.0 if len(h) == 8 else 1.0
            found.append((f"#{h[:6]}", alpha))
        else:
            errors.append(f"invalid hex color #{h}")
    matched_spans: list[tuple[int, int]] = []
    for m in _FUNC_COLOR_RE.finditer(v):
        matched_spans.append(m.span())
        kind = m.group(1).lower()
        raw_args = m.group(2).strip()
        has_comma = "," in raw_args
        has_slash = "/" in raw_args
        if has_comma and has_slash:
            errors.append(f"invalid color {m.group(0)!r}")
            continue
        if has_slash:
            if raw_args.count("/") != 1:
                errors.append(f"invalid color {m.group(0)!r}")
                continue
            main_s, alpha_s = (s.strip() for s in raw_args.split("/", 1))
            main_parts = [p for p in main_s.split() if p]
            if len(main_parts) != 3 or not alpha_s or len(alpha_s.split()) != 1:
                errors.append(f"invalid color {m.group(0)!r}")
                continue
            parts = main_parts + [alpha_s]
        elif has_comma:
            parts = [p.strip() for p in raw_args.split(",")]
            if len(parts) not in (3, 4) or any(not p for p in parts):
                errors.append(f"invalid color {m.group(0)!r}")
                continue
        else:
            parts = [p for p in raw_args.split() if p]
            if len(parts) != 3:
                errors.append(f"invalid color {m.group(0)!r}")
                continue
        try:
            def _cnum(raw_n: str) -> float:
                ns = raw_n.strip()
                if not _NUM_FULL_RE.match(ns):
                    raise ValueError(f"invalid color number: {raw_n!r}")
                return _finite(float(ns), raw_n)

            alpha = 1.0
            if len(parts) == 4:
                ap = parts[3]
                alpha = _finite(_cnum(ap[:-1]) / 100.0 if ap.endswith("%") else _cnum(ap), ap)
            if kind.startswith("rgb"):
                pct_flags = [p.endswith("%") for p in parts[:3]]
                if any(pct_flags) and not all(pct_flags):
                    raise ValueError("rgb channels must be all % or all unitless")
                rgb = [
                    round(_finite(_cnum(p[:-1]) * 2.55, p)) if p.endswith("%") else round(_finite(_cnum(p), p))
                    for p in parts[:3]
                ]
                r, g, b = (max(0, min(255, c)) for c in rgb)
            else:
                hp = parts[0].strip().lower()
                if hp.endswith("turn"):
                    h_raw = _finite(_cnum(hp[:-4]) * 360.0, hp)
                elif hp.endswith("grad"):
                    h_raw = _finite(_cnum(hp[:-4]) * 0.9, hp)
                elif hp.endswith("rad"):
                    h_raw = _finite(math.degrees(_cnum(hp[:-3])), hp)
                elif hp.endswith("deg"):
                    h_raw = _finite(_cnum(hp[:-3]), hp)
                else:
                    h_raw = _finite(_cnum(hp), hp)
                if not parts[1].endswith("%") or not parts[2].endswith("%"):
                    raise ValueError("hsl saturation/lightness must use %")
                hue = _finite((h_raw % 360.0) / 360.0, hp)
                sat = _finite(_cnum(parts[1][:-1]) / 100.0, parts[1])
                lig = _finite(_cnum(parts[2][:-1]) / 100.0, parts[2])
                rf, gf, bf = colorsys.hls_to_rgb(hue, max(0.0, min(1.0, lig)), max(0.0, min(1.0, sat)))
                r, g, b = (round(_finite(rf * 255, "hsl r")), round(_finite(gf * 255, "hsl g")), round(_finite(bf * 255, "hsl b")))
        except (ValueError, OverflowError):
            errors.append(f"invalid color {m.group(0)!r}")
            continue
        found.append((f"#{r:02X}{g:02X}{b:02X}", max(0.0, min(1.0, alpha))))
    for hm in _FUNC_COLOR_HEAD_RE.finditer(v):
        if not any(s <= hm.start() < e for s, e in matched_spans):
            errors.append(f"unclosed/malformed functional color in {v!r}")
    return found, errors


def _hex_pat(hx: str) -> re.Pattern[str]:
    raw = hx.lstrip("#").casefold()
    pat = _HEX_BOUNDARY_CACHE.get(raw)
    if pat is None:
        pat = re.compile(
            rf"(?:(?:%23|#)[0-9a-f]{{2}}{re.escape(raw)}|(?:%23|#){re.escape(raw)}(?:[0-9a-f]{{2}})?|0x[0-9a-f]{{2}}{re.escape(raw)}|0x{re.escape(raw)})(?![0-9a-f])",
            re.I,
        )
        _HEX_BOUNDARY_CACHE[raw] = pat
    return pat


def _scan_text_hexes(label: str, text: str, banned: frozenset[str]) -> list[str]:
    errors = [f"{label}: banned hex {hx}" for hx in sorted(banned) if _hex_pat(hx).search(text)]
    cols, c_errs = _normalize_colors_with_alpha(text)
    errors.extend(f"{label}: {ce}" for ce in c_errs)
    for hx, _ in cols:
        if hx in banned:
            msg = f"{label}: banned hex {hx}"
            if msg not in errors:
                errors.append(msg)
    return errors


def _path_bbox(d: str, mat: Matrix) -> tuple[float, float, float, float]:
    """Strict cursor-tokenized uppercase-MLHVZ SVG path bbox parser."""
    xs: list[float] = []
    ys: list[float] = []
    cx = cy = sx = sy = 0.0
    cmd = ""
    pos = 0
    n = len(d)
    args_for_cmd = 0
    saw_comma = False

    def skip_sep(*, allow_comma: bool) -> None:
        nonlocal pos, saw_comma
        saw_comma = False
        while pos < n and d[pos] in " \t\r\n,":
            if d[pos] == ",":
                if not allow_comma or saw_comma:
                    raise ValueError(f"illegal comma in path data at offset {pos}")
                saw_comma = True
            pos += 1

    def read_num() -> float:
        nonlocal pos
        m = _PATH_TOKEN_RE.match(d, pos)
        if not m or m.group(0).isalpha():
            raise ValueError(f"expected number in path data at offset {pos}: {d[pos:pos+10]!r}")
        pos = m.end()
        return _finite(float(m.group(0)), d)

    skip_sep(allow_comma=False)
    while pos < n:
        m = _PATH_TOKEN_RE.match(d, pos)
        if not m:
            raise ValueError(f"invalid character in path data at offset {pos}: {d[pos:pos+10]!r}")
        tok = m.group(0)
        if tok.isalpha():
            if saw_comma:
                raise ValueError(f"trailing comma before command {tok!r} at offset {pos}")
            if cmd in ("M", "L", "H", "V") and args_for_cmd == 0:
                raise ValueError(f"missing arguments for path command {cmd!r}")
            if tok not in ("M", "L", "H", "V", "Z"):
                raise ValueError(f"non-uppercase-MLHVZ path command {tok!r}")
            cmd = tok
            pos = m.end()
            args_for_cmd = 0
            if cmd == "Z":
                if not xs:
                    raise ValueError("Z command without prior subpath")
                cx, cy = sx, sy
                xs_pt, ys_pt = _apply(mat, cx, cy)
                xs.append(xs_pt)
                ys.append(ys_pt)
            skip_sep(allow_comma=False)
            continue
        if cmd == "":
            raise ValueError(f"path data must start with command near {tok!r}")
        if cmd == "Z":
            raise ValueError(f"unexpected argument after Z near {tok!r}")
        if cmd in ("M", "L"):
            nx = read_num()
            skip_sep(allow_comma=True)
            ny = read_num()
            cx, cy = nx, ny
            if cmd == "M":
                sx, sy = cx, cy
                cmd = "L"
            args_for_cmd += 2
        elif cmd == "H":
            cx = read_num()
            args_for_cmd += 1
        elif cmd == "V":
            cy = read_num()
            args_for_cmd += 1
        px, py = _apply(mat, cx, cy)
        xs.append(px)
        ys.append(py)
        skip_sep(allow_comma=True)
    if saw_comma:
        raise ValueError("trailing comma at end of path data")
    if cmd in ("M", "L", "H", "V") and args_for_cmd == 0:
        raise ValueError(f"missing arguments for trailing path command {cmd!r}")
    if not xs:
        raise ValueError("empty path data")
    return min(xs), min(ys), max(xs), max(ys)


def _parse_points(raw: str) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    nums: list[float] = []
    pos = 0
    n = len(raw)
    saw_comma = False
    while pos < n and raw[pos] in " \t\r\n":
        pos += 1
    while pos < n:
        m = re.match(_NUM_STR, raw[pos:])
        if not m:
            raise ValueError(f"invalid points coordinate near {raw[pos:pos+10]!r}")
        nums.append(_finite(float(m.group(0)), raw))
        pos += m.end()
        saw_comma = False
        while pos < n and raw[pos] in " \t\r\n,":
            if raw[pos] == ",":
                if saw_comma:
                    raise ValueError("consecutive commas in points attribute")
                saw_comma = True
            pos += 1
    if saw_comma or not nums or len(nums) % 2 != 0:
        raise ValueError(f"malformed points attribute: {raw!r}")
    for i in range(0, len(nums), 2):
        pts.append((nums[i], nums[i + 1]))
    return pts


def _eff_attr(st: dict[str, str], attrib: dict[str, str], name: str, default: str | None = None) -> str | None:
    if name in st:
        return st[name]
    if name in attrib:
        return attrib[name]
    return default


def _shape_bbox(node: ET.Element, st: dict[str, str], mat: Matrix) -> tuple[float, float, float, float]:
    tag = node.tag.rsplit("}", 1)[-1].lower()
    if tag == "rect":
        x = _parse_num(_eff_attr(st, node.attrib, "x", "0") or "0")
        y = _parse_num(_eff_attr(st, node.attrib, "y", "0") or "0")
        w = _parse_num(_eff_attr(st, node.attrib, "width", "0") or "0")
        h = _parse_num(_eff_attr(st, node.attrib, "height", "0") or "0")
        rx_s = _eff_attr(st, node.attrib, "rx")
        ry_s = _eff_attr(st, node.attrib, "ry")
        if w < 0 or h < 0:
            raise ValueError(f"negative rect width/height ({w}x{h})")
        if (rx_s is not None and _parse_num(rx_s) < 0) or (ry_s is not None and _parse_num(ry_s) < 0):
            raise ValueError("negative rect rx/ry")
        pts = [_apply(mat, x, y), _apply(mat, x + w, y), _apply(mat, x, y + h), _apply(mat, x + w, y + h)]
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)
    if tag == "path":
        return _path_bbox(node.attrib.get("d", ""), mat)
    if tag == "circle":
        cx = _parse_num(_eff_attr(st, node.attrib, "cx", "0") or "0")
        cy = _parse_num(_eff_attr(st, node.attrib, "cy", "0") or "0")
        r = _parse_num(_eff_attr(st, node.attrib, "r", "0") or "0")
        if r < 0:
            raise ValueError(f"negative circle radius {r}")
        tx, ty = _apply(mat, cx, cy)
        dx = r * math.hypot(mat[0], mat[2])
        dy = r * math.hypot(mat[1], mat[3])
        return tx - dx, ty - dy, tx + dx, ty + dy
    if tag == "ellipse":
        cx = _parse_num(_eff_attr(st, node.attrib, "cx", "0") or "0")
        cy = _parse_num(_eff_attr(st, node.attrib, "cy", "0") or "0")
        rx = _parse_num(_eff_attr(st, node.attrib, "rx", "0") or "0")
        ry = _parse_num(_eff_attr(st, node.attrib, "ry", "0") or "0")
        if rx < 0 or ry < 0:
            raise ValueError(f"negative ellipse radii ({rx},{ry})")
        tx, ty = _apply(mat, cx, cy)
        dx = math.hypot(mat[0] * rx, mat[2] * ry)
        dy = math.hypot(mat[1] * rx, mat[3] * ry)
        return tx - dx, ty - dy, tx + dx, ty + dy
    if tag == "line":
        x1 = _parse_num(_eff_attr(st, node.attrib, "x1", "0") or "0")
        y1 = _parse_num(_eff_attr(st, node.attrib, "y1", "0") or "0")
        x2 = _parse_num(_eff_attr(st, node.attrib, "x2", "0") or "0")
        y2 = _parse_num(_eff_attr(st, node.attrib, "y2", "0") or "0")
        p1, p2 = _apply(mat, x1, y1), _apply(mat, x2, y2)
        return min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1])
    if tag in ("polygon", "polyline"):
        pts = [_apply(mat, x, y) for x, y in _parse_points(node.attrib.get("points", ""))]
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)
    raise ValueError(f"unsupported shape tag <{tag}>")


def _pad_bbox(bbox: tuple[float, float, float, float], sw: float, mat: Matrix) -> tuple[float, float, float, float]:
    bx0, by0, bx1, by1 = (_finite(v, "bbox") for v in bbox)
    pad_x = _finite((_finite(sw, "stroke-width") * _finite(math.hypot(mat[0], mat[2]), "scale_x")) / 2.0, "pad_x")
    pad_y = _finite((_finite(sw, "stroke-width") * _finite(math.hypot(mat[1], mat[3]), "scale_y")) / 2.0, "pad_y")
    return (
        _finite(bx0 - pad_x, "bbox x0"),
        _finite(by0 - pad_y, "bbox y0"),
        _finite(bx1 + pad_x, "bbox x1"),
        _finite(by1 + pad_y, "bbox y1"),
    )


def _is_hidden_or_translucent(st: dict[str, str], attrib: dict[str, str]) -> bool:
    if (_eff_attr(st, attrib, "display", "") or "").strip().lower() == "none":
        return True
    if (_eff_attr(st, attrib, "visibility", "") or "").strip().lower() in ("hidden", "collapse"):
        return True
    for op_attr in ("opacity", "fill-opacity"):
        raw = _eff_attr(st, attrib, op_attr)
        if raw is not None:
            try:
                if _parse_num(raw) < 1.0:
                    return True
            except ValueError:
                return True
    return False


def _resolve_paint(raw: str | None, inherited: str, cur_color: str) -> str:
    if raw is None:
        return inherited
    low = raw.strip().lower()
    if low == "inherit":
        return inherited
    if low == "currentcolor":
        return cur_color
    return raw.strip()


def _check_svg_color_list(label: str, raw: str, product: str, errors: list[str]) -> list[tuple[str, float]]:
    pairs, errs = _normalize_colors_with_alpha(raw)
    errors.extend(f"{label}: {ce}" for ce in errs)
    v = (raw or "").strip()
    if v and v.lower() not in ("none", "transparent", "currentcolor", "inherit") and not pairs and not errs:
        errors.append(f"{label}: {product} SVG uses disallowed named/unrecognized color {v!r}")
    allowed = ALLOWED_SVG_HEXES_BY_PRODUCT.get(product)
    for hx, _ in pairs:
        if hx in BANNED_LEGACY_HEXES:
            errors.append(f"{label}: banned legacy hex {hx}")
        elif product == "shaft" and hx in ("#C4162A", "#526378"):
            errors.append(f"{label}: shaft SVG must not contain {hx}")
        elif product == "automatest" and hx == "#526378":
            errors.append(f"{label}: automatest SVG must not contain {hx}")
        elif allowed is not None and hx not in allowed:
            errors.append(f"{label}: {product} SVG uses off-palette hex {hx}")
    return pairs


def _has_parent_symlink(path: Path, base: Path) -> bool:
    cur = path
    base_res = base.resolve()
    while True:
        if cur.is_symlink():
            return True
        if cur == base or cur.resolve() == base_res or cur.parent == cur:
            return False
        cur = cur.parent


def _read_contained_bytes(path: Path, root: Path, label: str) -> tuple[bytes | None, str | None]:
    try:
        if _has_parent_symlink(path, root) or not path.is_file():
            return None, f"{label}: missing or symlink"
        if not path.resolve().is_relative_to(root.resolve()):
            return None, f"{label}: escapes repository root"
        return path.read_bytes(), None
    except OSError as exc:
        return None, f"{label}: unreadable ({exc})"


def _check_svg(label: str, raw_bytes: bytes, product: str, expected_aria: str, is_dark: bool) -> tuple[list[str], tuple[float, float] | None]:
    errors: list[str] = []
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{label}: invalid UTF-8 ({exc})"], None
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
        return errors + [f"{label}: invalid XML ({exc})"], None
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
        return errors + [f"{label}: invalid width/height ({exc})"], None
    if canvas_h != WIDE_LOCKUP_H or canvas_w <= 0:
        errors.append(f"{label}: dimensions {canvas_w:g}x{canvas_h:g} invalid (expected height {int(WIDE_LOCKUP_H)})")
    vb_raw = (xml_root.attrib.get("viewBox") or "").strip()
    try:
        vb = [_parse_num(v) for v in re.split(r"[\s,]+", vb_raw) if v]
    except ValueError:
        vb = []
    if len(vb) != 4 or vb[0] != 0.0 or vb[1] != 0.0 or abs(vb[2] - canvas_w) > 0.01 or abs(vb[3] - WIDE_LOCKUP_H) > 0.01:
        errors.append(f"{label}: viewBox {vb_raw!r} != '0 0 {canvas_w:g} {int(WIDE_LOCKUP_H)}'")
    par = (xml_root.attrib.get("preserveAspectRatio") or "").strip().lower()
    if "none" in par.split():
        errors.append(f"{label}: preserveAspectRatio must not contain 'none'")

    style_cache: dict[int, dict[str, str]] = {}
    for el in xml_root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag in _SVG_FORBIDDEN_TAGS or (el is not xml_root and tag == "svg"):
            errors.append(f"{label}: forbidden SVG tag <{tag}>")
        st, st_pairs, st_errs = _parse_style(el.attrib.get("style", ""))
        style_cache[id(el)] = st
        errors.extend(f"{label}: {se}" for se in st_errs)
        for attr, val in el.attrib.items():
            aname = attr.rsplit("}", 1)[-1].lower()
            if aname.startswith("on") or aname in ("href", "base", "clip-path", "mask"):
                errors.append(f"{label}: forbidden SVG attribute {attr!r}")
            if "\\" in val:
                errors.append(f"{label}: forbidden backslash in attribute {attr!r}")
            if _SVG_FORBIDDEN_URI_RE.search(val):
                errors.append(f"{label}: forbidden URI/function in attribute {attr!r}")
            if aname in _SVG_COLOR_ATTRS:
                _check_svg_color_list(label, val, product, errors)
            elif aname != "style":
                cols, _ = _normalize_colors_with_alpha(val)
                for hx, _ in cols:
                    if hx in BANNED_LEGACY_HEXES:
                        errors.append(f"{label}: banned legacy hex {hx}")
                    if product == "shaft" and hx in ("#C4162A", "#526378"):
                        errors.append(f"{label}: shaft SVG must not contain {hx}")
                    elif product == "automatest" and hx == "#526378":
                        errors.append(f"{label}: automatest SVG must not contain {hx}")
        for k, v in st_pairs:
            if k not in _SVG_ALLOWED_STYLE_PROPS:
                errors.append(f"{label}: forbidden/unsupported SVG style property {k!r}")
            if k in _SVG_COLOR_ATTRS:
                _check_svg_color_list(label, v, product, errors)
            elif k in ("width", "height", "stroke-width", "r", "rx", "ry"):
                try:
                    if _parse_num(v) < 0:
                        errors.append(f"{label}: negative style {k}={v!r}")
                except ValueError as exc:
                    errors.append(f"{label}: invalid style {k} ({exc})")
        for k in ("width", "height", "stroke-width", "r", "rx", "ry"):
            if k in el.attrib:
                try:
                    if _parse_num(el.attrib[k]) < 0:
                        errors.append(f"{label}: negative {k}={el.attrib[k]!r}")
                except ValueError as exc:
                    errors.append(f"{label}: invalid {k} ({exc})")
        if tag == "path":
            bad = {c for c in re.findall(r"[A-Za-z]", el.attrib.get("d", "")) if c not in "MLHVZ"}
            if bad:
                errors.append(f"{label}: non-uppercase-MLHVZ path commands {sorted(bad)}")

    if len(xml_root) != 2 or any(ch.tag.rsplit("}", 1)[-1] != "g" for ch in xml_root):
        return errors + [f"{label}: expected exactly 2 <g> children (emblem + wordmark)"], (canvas_w, canvas_h)
    groups = list(xml_root)

    try:
        m_root = _parse_transform(xml_root.attrib.get("transform", ""))
        m_tile_grp = _mul(m_root, _parse_transform(groups[0].attrib.get("transform", "")))
    except ValueError as exc:
        return errors + [f"{label}: geometry error ({exc})"], (canvas_w, canvas_h)

    root_st = style_cache[id(xml_root)]
    g0_st = style_cache[id(groups[0])]
    root_hidden = _is_hidden_or_translucent(root_st, xml_root.attrib)
    g0_hidden = root_hidden or _is_hidden_or_translucent(g0_st, groups[0].attrib)
    root_color = _resolve_paint(_eff_attr(root_st, xml_root.attrib, "color"), "", "")
    g0_color = _resolve_paint(_eff_attr(g0_st, groups[0].attrib, "color"), root_color, root_color)
    root_fill = _resolve_paint(_eff_attr(root_st, xml_root.attrib, "fill"), "", root_color)
    g0_fill = _resolve_paint(_eff_attr(g0_st, groups[0].attrib, "fill"), root_fill, g0_color)
    try:
        root_sw = _parse_num(_eff_attr(root_st, xml_root.attrib, "stroke-width", "0") or "0")
        g0_sw = _parse_num(_eff_attr(g0_st, groups[0].attrib, "stroke-width", str(root_sw)) or str(root_sw))
    except ValueError as exc:
        return errors + [f"{label}: invalid stroke-width ({exc})"], (canvas_w, canvas_h)

    tile_rects = [ch for ch in groups[0] if ch.tag.rsplit("}", 1)[-1].lower() == "rect"]
    if not tile_rects:
        return errors + [f"{label}: missing squircle tile <rect>"], (canvas_w, canvas_h)
    tile_node = tile_rects[0]
    tile_st = style_cache[id(tile_node)]
    tile_inner_bbox: tuple[float, float, float, float] | None = None
    valid_white_tile: tuple[float, float, float, float] | None = None
    emblem_right: float | None = None
    try:
        tile_mat = _mul(m_tile_grp, _parse_transform(tile_node.attrib.get("transform", "")))
        tile_sw = _parse_num(_eff_attr(tile_st, tile_node.attrib, "stroke-width", str(g0_sw)) or str(g0_sw))
        if tile_sw < 0:
            raise ValueError(f"negative tile stroke-width {tile_sw}")
        tile_inner_bbox = _shape_bbox(tile_node, tile_st, tile_mat)
        if (tile_inner_bbox[2] - tile_inner_bbox[0]) <= 0 or (tile_inner_bbox[3] - tile_inner_bbox[1]) <= 0:
            raise ValueError("non-positive tile <rect> dimensions")
        tile_outer = _pad_bbox(tile_inner_bbox, tile_sw, tile_mat)
        emblem_right = tile_outer[2]
        if tile_outer[0] < 0.0 or tile_outer[1] < 0.0 or tile_outer[2] > canvas_w or tile_outer[3] > canvas_h:
            errors.append(f"{label}: emblem tile overflows canvas")
        tile_color = _resolve_paint(_eff_attr(tile_st, tile_node.attrib, "color"), g0_color, g0_color)
        tile_fill = _resolve_paint(_eff_attr(tile_st, tile_node.attrib, "fill"), g0_fill, tile_color)
        tile_tf = tile_fill.strip()
        tile_pairs, tile_errs = _normalize_colors_with_alpha(tile_tf)
        single_color = bool(_HEX_RE.fullmatch(tile_tf) or _FUNC_COLOR_RE.fullmatch(tile_tf))
        if (
            not g0_hidden
            and not _is_hidden_or_translucent(tile_st, tile_node.attrib)
            and single_color
            and not tile_errs
            and len(tile_pairs) == 1
            and tile_pairs[0][0] == "#FFFFFF"
            and tile_pairs[0][1] >= 1.0
        ):
            valid_white_tile = tile_inner_bbox
    except ValueError as exc:
        errors.append(f"{label}: tile geometry error ({exc})")

    wm_paths_found = 0
    wm_left = wm_right = wm_top = wm_bot = None

    def walk(
        node: ET.Element,
        mat: Matrix,
        inh_fill: str,
        inh_stroke: str,
        inh_color: str,
        inh_sw: float,
        in_group: int,
        hidden: bool,
    ) -> None:
        nonlocal emblem_right, wm_paths_found, wm_left, wm_right, wm_top, wm_bot
        tag = node.tag.rsplit("}", 1)[-1].lower()
        st = style_cache.get(id(node), {})
        try:
            loc = _parse_transform(node.attrib.get("transform", ""))
            cur_mat = _mul(mat, loc)
        except ValueError as exc:
            errors.append(f"{label}: geometry error ({exc})")
            return
        cur_color = _resolve_paint(_eff_attr(st, node.attrib, "color"), inh_color, inh_color)
        cur_fill = _resolve_paint(_eff_attr(st, node.attrib, "fill"), inh_fill, cur_color)
        cur_stroke = _resolve_paint(_eff_attr(st, node.attrib, "stroke"), inh_stroke, cur_color)
        cur_hidden = hidden or _is_hidden_or_translucent(st, node.attrib)
        sw_raw = _eff_attr(st, node.attrib, "stroke-width")
        cur_sw = inh_sw
        if sw_raw is not None:
            try:
                cur_sw = _parse_num(sw_raw)
            except ValueError as exc:
                errors.append(f"{label}: geometry error ({exc})")
                return
            if cur_sw < 0:
                errors.append(f"{label}: negative stroke-width {cur_sw}")
                return

        if is_dark and in_group != 0:
            for paint_val in (cur_fill, cur_stroke):
                cols, _ = _normalize_colors_with_alpha(paint_val)
                if any(col == "#00335C" for col, _ in cols):
                    errors.append(f"{label}: dark SVG uses #00335C outside white emblem tile")
                    break

        if tag in _SVG_SHAPE_TAGS:
            try:
                raw_bb = _shape_bbox(node, st, cur_mat)
                pad_bb = _pad_bbox(raw_bb, cur_sw, cur_mat)
            except ValueError as exc:
                errors.append(f"{label}: geometry error ({exc})")
                return
            if pad_bb[0] < 0.0 or pad_bb[1] < 0.0 or pad_bb[2] > canvas_w or pad_bb[3] > canvas_h:
                errors.append(f"{label}: geometry overflows canvas on <{tag}>")
            if in_group == 0:
                emblem_right = pad_bb[2] if emblem_right is None else max(emblem_right, pad_bb[2])
                if is_dark:
                    uses_navy = any(
                        col == "#00335C"
                        for pv in (cur_fill, cur_stroke)
                        for col, _ in _normalize_colors_with_alpha(pv)[0]
                    )
                    if uses_navy:
                        if valid_white_tile is None:
                            errors.append(f"{label}: dark SVG uses #00335C without opaque visible white emblem tile")
                        else:
                            tx0, ty0, tx1, ty1 = valid_white_tile
                            if pad_bb[0] < tx0 - 0.01 or pad_bb[1] < ty0 - 0.01 or pad_bb[2] > tx1 + 0.01 or pad_bb[3] > ty1 + 0.01:
                                errors.append(f"{label}: dark SVG #00335C <{tag}> overflows white emblem tile")
            elif in_group == 1:
                if tag == "path":
                    wm_paths_found += 1
                    if cur_hidden:
                        errors.append(f"{label}: wordmark <path> must be visible and opaque")
                wm_left = pad_bb[0] if wm_left is None else min(wm_left, pad_bb[0])
                wm_right = pad_bb[2] if wm_right is None else max(wm_right, pad_bb[2])
                wm_top = pad_bb[1] if wm_top is None else min(wm_top, pad_bb[1])
                wm_bot = pad_bb[3] if wm_bot is None else max(wm_bot, pad_bb[3])

        for idx, ch in enumerate(node):
            child_group = idx if node is xml_root else in_group
            walk(ch, cur_mat, cur_fill, cur_stroke, cur_color, cur_sw, child_group, cur_hidden)

    walk(xml_root, IDENTITY, "", "", "", 0.0, -1, False)

    if wm_paths_found == 0:
        errors.append(f"{label}: missing wordmark <path>")
    elif wm_left is not None and emblem_right is not None:
        gap = wm_left - emblem_right
        if gap < 67.2:
            errors.append(f"{label}: optical gap={gap:.2f}px < 67.2px (0.35H)")
        if (wm_right is not None and wm_right > canvas_w) or (wm_top is not None and wm_top < 0.0) or (wm_bot is not None and wm_bot > canvas_h) or wm_left < 0.0:
            errors.append(f"{label}: geometry overflows canvas")

    return errors, (canvas_w, canvas_h)


def _check_mono_value(val: str) -> str | None:
    if _CSS_URL_RE.search(val) or "var(" in val.lower():
        return f"invalid --caliber-font-mono value {val!r}"
    raw_fams = [p.strip() for p in _split_top_level(val, ",")]
    fams = [_unquote_css_str(p).strip() for p in raw_fams]
    if not fams or any(not f for f in fams):
        return f"empty family in --caliber-font-mono value {val!r}"
    if fams[0] != "IBM Plex Mono":
        return f"--caliber-font-mono must start with 'IBM Plex Mono', got {fams[0]!r}"
    if raw_fams[-1].lower() != "monospace":
        return f"--caliber-font-mono must end with unquoted monospace keyword, got {raw_fams[-1]!r}"
    for f in fams:
        if f.lower() not in ALLOWED_MONO_FAMILIES:
            return f"--caliber-font-mono contains disallowed non-mono family {f!r}"
    return None


def _check_css(css_raw: bytes) -> list[str]:
    label = "profile/assets/fonts/caliber-duo.css"
    errors: list[str] = []
    try:
        raw_text = css_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{label}: invalid UTF-8 ({exc})"]
    if "automa-test" in raw_text.casefold():
        errors.append(f"{label}: forbidden legacy AUTOMA-TEST string")
    css, strip_errs = _strip_css_comments(raw_text)
    errors.extend(f"{label}: {se}" for se in strip_errs)
    if strip_errs:
        return errors
    if _CSS_BAD_RE.search(css):
        errors.append(f"{label}: forbidden @import, external/active URI, or escape")
    errors.extend(_scan_text_hexes(label, css, BANNED_CSS_HEXES))

    blocks, parse_errs = _parse_css_tree(css)
    errors.extend(f"{label}: {pe}" for pe in parse_errs)
    if parse_errs:
        return errors

    found_ff_tuples: list[tuple[str, str, str]] = []
    root_mono_count = 0

    # Iterative stack traversal with no depth clamping.
    stack: list[_CssBlock] = list(reversed(blocks))
    while stack:
        blk = stack.pop()
        is_ff = blk.prelude.lower() == "@font-face"
        if is_ff:
            if blk.is_nested:
                errors.append(f"{label}: nested @font-face block is forbidden")
            if blk.children:
                errors.append(f"{label}: @font-face must not contain nested blocks")
            props: dict[str, str] = {}
            for d_raw in blk.decls_raw:
                parsed = _split_decl(d_raw)
                if parsed is None:
                    errors.append(f"{label}: malformed @font-face declaration {d_raw!r}")
                    continue
                k, v = parsed[0].lower(), parsed[1]
                if k in props:
                    errors.append(f"{label}: duplicate @font-face property {k!r}")
                if k not in _ALLOWED_FF_PROPS:
                    errors.append(f"{label}: unexpected @font-face property {k!r}")
                props[k] = v
                if re.search(r"#[0-9a-fA-F]{5}(?![0-9a-fA-F])|#[0-9a-fA-F]{7}(?![0-9a-fA-F])", v):
                    errors.append(f"{label}: invalid hex length in {v!r}")
            fam = _unquote_css_str(props.get("font-family", ""))
            wt = props.get("font-weight", "").strip()
            fst = props.get("font-style", "").strip().lower()
            fdp = props.get("font-display", "").strip().lower()
            src_raw = props.get("src", "")
            sm = _CSS_SRC_RE.match(src_raw)
            if not sm:
                errors.append(f"{label}: invalid @font-face src {src_raw!r}")
            else:
                src_url = next(g for g in sm.groups()[:3] if g is not None)
                src_fmt = next(g for g in sm.groups()[3:] if g is not None).lower()
                if src_fmt != "woff2":
                    errors.append(f"{label}: @font-face format must be 'woff2', got {src_fmt!r}")
                tup = (fam, wt, src_url)
                found_ff_tuples.append(tup)
                if tup not in CALIBER_FONT_FACE_TUPLES:
                    errors.append(f"{label}: unexpected @font-face tuple {tup!r}")
            if fst != "normal":
                errors.append(f"{label}: @font-face font-style must be 'normal', got {fst!r}")
            if fdp != "swap":
                errors.append(f"{label}: @font-face font-display must be 'swap', got {fdp!r}")
            if len(list(_CSS_URL_RE.finditer(" ".join(blk.decls_raw)))) != 1:
                errors.append(f"{label}: @font-face must declare exactly 1 url()")
        else:
            if _CSS_URL_RE.search(blk.prelude):
                errors.append(f"{label}: url() forbidden outside @font-face")
            if re.search(r"#[0-9a-fA-F]{5}(?![0-9a-fA-F])|#[0-9a-fA-F]{7}(?![0-9a-fA-F])", blk.prelude):
                errors.append(f"{label}: invalid hex length in selector {blk.prelude!r}")
            is_root = bool(re.search(r"(?<!:):root(?=[.#[:]|(?:\s*(?:$|[),])))", blk.prelude, re.I))
            for d_raw in blk.decls_raw:
                parsed = _split_decl(d_raw)
                if parsed is None:
                    errors.append(f"{label}: malformed CSS declaration {d_raw!r}")
                    continue
                k, v = parsed[0].lower(), parsed[1]
                if _CSS_URL_RE.search(v):
                    errors.append(f"{label}: url() forbidden outside @font-face")
                if re.search(r"#[0-9a-fA-F]{5}(?![0-9a-fA-F])|#[0-9a-fA-F]{7}(?![0-9a-fA-F])", v):
                    errors.append(f"{label}: invalid hex length in {v!r}")
                if k == "--caliber-font-mono":
                    if is_root:
                        root_mono_count += 1
                    m_err = _check_mono_value(v)
                    if m_err:
                        errors.append(f"{label}: {m_err}")
            for ch in reversed(blk.children):
                stack.append(ch)

    if sorted(found_ff_tuples) != sorted(CALIBER_FONT_FACE_TUPLES):
        errors.append(f"{label}: @font-face tuples {sorted(found_ff_tuples)} != {sorted(CALIBER_FONT_FACE_TUPLES)}")
    if root_mono_count != 1:
        errors.append(f"{label}: :root must declare --caliber-font-mono exactly once (found {root_mono_count})")
    return errors


def _check_fonts(root: Path, assets: Path) -> list[str]:
    errors: list[str] = []
    fonts_dir = assets / "fonts"
    if _has_parent_symlink(fonts_dir, root) or not fonts_dir.is_dir() or not fonts_dir.resolve().is_relative_to(root.resolve()):
        return ["profile/assets/fonts: missing, symlink, or escapes repo root"]
    expected = set(CALIBER_FONTS_EXPECTED) | set(CALIBER_TTFS_EXPECTED) | {"caliber-duo.css", "caliber-duo-font-manifest.json"}
    for p in sorted(fonts_dir.iterdir()):
        if p.is_symlink():
            errors.append(f"profile/assets/fonts/{p.name}: unexpected symlink")
        elif p.name not in expected:
            errors.append(f"profile/assets/fonts: unexpected extra file {p.name!r}")
    manifest_label = "profile/assets/fonts/caliber-duo-font-manifest.json"
    manifest_raw, m_err = _read_contained_bytes(fonts_dir / "caliber-duo-font-manifest.json", root, manifest_label)
    if m_err is not None or manifest_raw is None:
        return errors + [m_err or f"{manifest_label}: missing"]
    try:
        manifest = json.loads(manifest_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return errors + [f"{manifest_label}: unreadable ({exc})"]
    if not isinstance(manifest, dict):
        return errors + [f"{manifest_label}: root must be an object"]
    if "pendingUpstream" in manifest:
        errors.append(f"{manifest_label}: unexpected pendingUpstream section after full v1.0.0 sync")
    for mk, mv in (
        ("schema", "caliber-font-manifest/v1"),
        ("version", "1.0.0"),
        ("fontSuiteId", "caliber-duo-v1"),
        ("geometry", "caliber-v1"),
    ):
        if manifest.get(mk) != mv:
            errors.append(f"{manifest_label}: {mk}={manifest.get(mk)!r} != {mv!r}")
    naming = manifest.get("namingAndCasingRule")
    if not isinstance(naming, dict):
        errors.append(f"{manifest_label}: namingAndCasingRule must be an object")
    else:
        if naming.get("policy") != "space-separated-title-case-everywhere":
            errors.append(
                f"{manifest_label}: namingAndCasingRule.policy={naming.get('policy')!r} != 'space-separated-title-case-everywhere'"
            )
        cnames = naming.get("canonicalNames")
        if cnames != CANONICAL_MANIFEST_NAMES:
            errors.append(
                f"{manifest_label}: namingAndCasingRule.canonicalNames mismatch ({cnames!r} != {CANONICAL_MANIFEST_NAMES!r})"
            )

    fonts_list = manifest.get("fonts")
    by_file: dict[str, dict[str, object]] = {}
    ttfs_by_file: dict[str, dict[str, object]] = {}
    seen_tuples: set[tuple[str, int, str, str]] = set()
    if not isinstance(fonts_list, list):
        errors.append(f"{manifest_label}: fonts must be a list")
    else:
        for entry in fonts_list:
            if not isinstance(entry, dict):
                errors.append(f"{manifest_label}: invalid non-object font entry {entry!r}")
                continue
            fam = entry.get("family")
            wt = entry.get("weight")
            wobj = entry.get("woff2")
            tobj = entry.get("ttf")
            wfile = wobj.get("file") if isinstance(wobj, dict) else None
            tfile = tobj.get("file") if isinstance(tobj, dict) else None
            if (
                not isinstance(fam, str)
                or isinstance(wt, bool)
                or not isinstance(wt, int)
                or not isinstance(wfile, str)
                or not isinstance(tfile, str)
            ):
                errors.append(f"{manifest_label}: malformed canonical fields in font entry {entry!r}")
                continue
            tup = (fam, wt, wfile, tfile)
            if tup not in CALIBER_MANIFEST_ENTRIES:
                errors.append(f"{manifest_label}: non-canonical font entry {tup!r}")
            elif tup in seen_tuples:
                errors.append(f"{manifest_label}: duplicate font entry {tup!r}")
            seen_tuples.add(tup)
            if wfile in by_file:
                errors.append(f"{manifest_label}: duplicate entry for {wfile}")
            else:
                by_file[wfile] = wobj  # type: ignore[assignment]
            if tfile in ttfs_by_file:
                errors.append(f"{manifest_label}: duplicate entry for {tfile}")
            else:
                ttfs_by_file[tfile] = tobj  # type: ignore[assignment]
        if len(fonts_list) != len(CALIBER_MANIFEST_ENTRIES):
            errors.append(f"{manifest_label}: expected {len(CALIBER_MANIFEST_ENTRIES)} font entries, got {len(fonts_list)}")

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
            errors.append(f"{manifest_label}: missing entry for {fname}")
            continue
        mbytes = meta.get("bytes")
        if isinstance(mbytes, bool) or not isinstance(mbytes, int) or mbytes != len(data):
            errors.append(f"profile/assets/fonts/{fname}: byte count {len(data)} != manifest {mbytes!r}")
        got_sha = hashlib.sha256(data).hexdigest()
        msha = meta.get("sha256")
        if not isinstance(msha, str) or not _SHA256_RE.match(msha) or msha != got_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != manifest {str(msha)[:12]}")
        pinned_sha = CALIBER_FONT_SHA256.get(fname)
        if pinned_sha is None or got_sha != pinned_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != canonical pin {str(pinned_sha)[:12]}")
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
            errors.append(f"{manifest_label}: missing entry for {fname}")
            continue
        mbytes = meta.get("bytes")
        if isinstance(mbytes, bool) or not isinstance(mbytes, int) or mbytes != len(data):
            errors.append(f"profile/assets/fonts/{fname}: byte count {len(data)} != manifest {mbytes!r}")
        got_sha = hashlib.sha256(data).hexdigest()
        msha = meta.get("sha256")
        if not isinstance(msha, str) or not _SHA256_RE.match(msha) or msha != got_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != manifest {str(msha)[:12]}")
        pinned_sha = CALIBER_FONT_SHA256.get(fname)
        if pinned_sha is None or got_sha != pinned_sha:
            errors.append(f"profile/assets/fonts/{fname}: sha256 {got_sha[:12]} != canonical pin {str(pinned_sha)[:12]}")

    css_raw, c_err = _read_contained_bytes(fonts_dir / "caliber-duo.css", root, "profile/assets/fonts/caliber-duo.css")
    if c_err is not None or css_raw is None:
        errors.append(c_err or "profile/assets/fonts/caliber-duo.css: missing")
    else:
        errors.extend(_check_css(css_raw))
    return errors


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


_DUAL_THEME_ASSET_RE = re.compile(r"^(.*)-(light|dark)\.(svg|gif|png|webp)$", re.I)
_GH_MODE_FRAGMENTS = frozenset({"gh-light-mode-only", "gh-dark-mode-only"})
_UNSAFE_HREF_SCHEME_RE = re.compile(r"^\s*(?:javascript|vbscript|data|file):", re.I)
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s]+))[^)\n]*\)")


def _safe_urlsplit(url: str):
    try:
        return urlsplit(url)
    except ValueError:
        return None


def _read_raster_dims(raw: bytes, ext: str, label: str) -> tuple[list[str], tuple[float, float] | None]:
    low = ext.lower()
    if low == ".gif":
        if len(raw) < 10 or raw[:6] not in (b"GIF87a", b"GIF89a"):
            return [f"{label}: invalid GIF header"], None
        w, h = struct.unpack("<HH", raw[6:10])
    elif low == ".png":
        if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
            return [f"{label}: invalid PNG IHDR header"], None
        w, h = struct.unpack(">II", raw[16:24])
    elif low == ".webp":
        if len(raw) < 30 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
            return [f"{label}: invalid WebP header"], None
        chunk = raw[12:16]
        if chunk == b"VP8X":
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
        elif chunk == b"VP8L" and raw[20] == 0x2F:
            bits = int.from_bytes(raw[21:25], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
        elif chunk == b"VP8 " and raw[23:26] == b"\x9d\x01\x2a":
            w = struct.unpack("<H", raw[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", raw[28:30])[0] & 0x3FFF
        else:
            return [f"{label}: unsupported/invalid WebP chunk {chunk!r}"], None
    else:
        return [], None
    if w <= 0 or h <= 0:
        return [f"{label}: non-positive raster dimensions {w}x{h}"], None
    return [], (float(w), float(h))


def _dual_theme_split(asset_name: str | None) -> tuple[str, str] | None:
    if not asset_name:
        return None
    m = _DUAL_THEME_ASSET_RE.match(asset_name)
    if not m:
        return None
    return f"{m.group(1).lower()}.{m.group(3).lower()}", m.group(2).lower()


class _PictureParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pictures: list[dict[str, object]] = []
        self.standalone_imgs: list[tuple[dict[str, str], str | None]] = []
        self._stack: list[dict[str, object]] = []
        self._a_stack: list[str] = []
        self.unclosed = False
        self.unclosed_a = False

    def _record_tag(self, tag: str, attrs: list[tuple[str, str | None]], *, self_closing: bool) -> None:
        t = tag.lower()
        amap: dict[str, str] = {}
        for k, v in attrs:
            amap.setdefault(k.lower(), v if v is not None else "")
        if t == "a" and not self_closing:
            # HTML5 implicitly closes an open <a> when another <a> starts.
            if self._a_stack:
                self._a_stack.pop()
            self._a_stack.append(amap.get("href", ""))
        elif t == "picture":
            parent_href = self._a_stack[-1] if self._a_stack else None
            pic_obj: dict[str, object] = {"sources": [], "source_attrs": [], "imgs": [], "parent_href": parent_href}
            if self_closing:
                self.pictures.append(pic_obj)
            else:
                self._stack.append(pic_obj)
        elif self._stack:
            if t == "source" and "srcset" in amap:
                self._stack[-1]["sources"].append(amap["srcset"])  # type: ignore[union-attr]
                self._stack[-1]["source_attrs"].append(amap)  # type: ignore[union-attr]
            elif t == "img":
                self._stack[-1]["imgs"].append(amap)  # type: ignore[union-attr]
        elif t == "img":
            parent_href = self._a_stack[-1] if self._a_stack else None
            self.standalone_imgs.append((amap, parent_href))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record_tag(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record_tag(tag, attrs, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "picture" and self._stack:
            self.pictures.append(self._stack.pop())
        elif t == "a" and self._a_stack:
            self._a_stack.pop()

    def close(self) -> None:
        super().close()
        if self._stack:
            self.unclosed = True
        if self._a_stack:
            self.unclosed_a = True


def _resolve_asset_ref(ref: str, assets: Path, root: Path) -> Path | None:
    if not ref or "\\" in ref:
        return None
    parts = ref.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    target = assets.joinpath(*parts)
    if _has_parent_symlink(target, root) or not target.is_file():
        return None
    if not target.resolve().is_relative_to(assets.resolve()):
        return None
    return target


def _unquote_stable(raw: str) -> str:
    cur = raw
    for _ in range(5):
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


class _ProseExtractor(HTMLParser):
    _BLOCK_TAGS = frozenset({
        "address", "article", "aside", "blockquote", "br", "center", "dd", "details", "div",
        "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2",
        "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p",
        "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead",
        "tr", "ul",
    })

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _extract_svg_name_from_ref(ref: str) -> str | None:
    raw_orig = ref.strip().split("?", 1)[0].split("#", 1)[0]
    raw_unq = _unquote_stable(raw_orig).split("?", 1)[0].split("#", 1)[0]
    candidates: list[str] = [raw_orig]
    for extra in (raw_unq, re.sub(r"\s", "%20", raw_unq)):
        if extra not in candidates:
            candidates.append(extra)
    for cand in candidates:
        m = _RAW_ASSET_URL_RE.fullmatch(cand)
        if m:
            return _unquote_stable(m.group(2)).split("?", 1)[0].split("#", 1)[0]
        cm = _CENTRAL_HERO_URL_RE.fullmatch(cand)
        if cm and cand == raw_orig:
            rel = cm.group(2)
            if not any(p in ("", ".", "..") for p in rel.split("/")):
                return rel
        if _EXT_URL_RE.fullmatch(cand):
            continue
        lm = _LOCAL_ASSET_RE.fullmatch(cand)
        if lm:
            return _unquote_stable(lm.group(1)).split("?", 1)[0].split("#", 1)[0]
    return None


def _extract_shields_urls(s: str) -> list[str]:
    urls: list[str] = []
    matches = list(_SHIELDS_HOST_RE.finditer(s))
    n = len(s)
    last_end = 0
    for idx, m in enumerate(matches):
        if m.start() < last_end:
            continue
        i = m.end()
        depth = 0
        nxt_idx = idx + 1
        broke_before_next = False
        while i < n:
            while nxt_idx < len(matches) and matches[nxt_idx].start() < i:
                nxt_idx += 1
            if (
                nxt_idx < len(matches)
                and i == matches[nxt_idx].start()
                and i >= 1
                and s[i - 1] == "("
                and (i < 2 or s[i - 2] != "=")
            ):
                broke_before_next = True
                break
            ch = s[i]
            if ch == "\\" and i + 1 < n and s[i + 1] in "()\\":
                i += 2
                continue
            if ch.isspace() or ch in "\"'<>":
                break
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            i += 1
        last_end = i
        url_part = s[m.start():i - 1] if broke_before_next else s[m.start():i]
        if broke_before_next and url_part.endswith("]"):
            b_depth = 0
            open_b = -1
            for j in range(len(url_part) - 1, -1, -1):
                if url_part[j] == "]":
                    b_depth += 1
                elif url_part[j] == "[":
                    b_depth -= 1
                    if b_depth == 0:
                        open_b = j
                        break
            if open_b != -1:
                cut = open_b - 1 if open_b > 0 and url_part[open_b - 1] == "!" else open_b
                url_part = url_part[:cut]
        urls.append(url_part)
    return urls


def _trim_badge_token_trailers(t: str) -> str:
    depth = 0
    for idx, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                t = t[:idx]
                break
            depth -= 1
    return t.rstrip("/\\").strip()


def _check_badge_token(tok: str) -> str | None:
    t = _trim_badge_token_trailers(re.sub(r"[\t\r\n]+", "", _unquote_stable(tok)).strip())
    if not t:
        return None
    if t.lower() in BANNED_BADGE_NAMES:
        return f"disallowed named color {t.lower()!r}"
    if re.fullmatch(r"(?:#)?[0-9a-fA-F]{3,8}", t):
        h = t.lstrip("#").upper()
        if len(h) in (3, 4):
            norm = "".join(c * 2 for c in h[:3])
            return f"disallowed hex #{norm}" if norm in BANNED_BADGE_HEXES else None
        if len(h) in (6, 8):
            if h[:6] in BANNED_BADGE_HEXES:
                return f"disallowed hex #{h[:6]}"
            if len(h) == 8 and h[2:] in BANNED_BADGE_HEXES:
                return f"disallowed hex #{h[2:]}"
        else:
            return f"invalid hex color #{h}"
        return None
    if re.fullmatch(r"(?:rgba?|hsla?)", t, re.I):
        return f"incomplete/invalid color function {t!r}"
    cols, errs = _normalize_colors_with_alpha(t)
    if errs:
        return f"invalid color token {t!r}"
    for hx, _ in cols:
        bare = hx.lstrip("#")
        if bare in BANNED_BADGE_HEXES:
            return f"disallowed hex #{bare}"
    return None


def _check_shields_url(url: str) -> list[str]:
    errors: list[str] = []
    init_clean = re.sub(r"[\t\r\n]+", "", html.unescape(url))
    queue: list[str] = [init_clean]
    queued: set[str] = {init_clean}
    seen: set[str] = set()
    max_urls = 64
    limit_hit = False
    while queue:
        clean = queue.pop(0)
        if clean in seen:
            continue
        seen.add(clean)
        sp = _safe_urlsplit(clean)
        if sp is None:
            errors.append(f"profile/README.md: malformed shields badge URL {clean!r}")
            continue
        cand_segs: list[str] = []
        seen_raw_segs: set[str] = set()
        for path_src in (sp.path, _unquote_stable(sp.path)):
            segs = [seg for seg in path_src.replace("\\", "/").split("/") if seg]
            for idx, seg in enumerate(segs):
                if seg.lower() == "badge" and idx + 1 < len(segs):
                    s_cand = segs[idx + 1]
                    if s_cand not in seen_raw_segs:
                        seen_raw_segs.add(s_cand)
                        cand_segs.append(s_cand)
            if segs and segs[-1] not in seen_raw_segs:
                seen_raw_segs.add(segs[-1])
                cand_segs.append(segs[-1])
        seen_tails: set[str] = set()
        for raw_seg in cand_segs:
            seg_unq = _unquote_stable(raw_seg)
            seg_variants: list[str] = [seg_unq]
            if ")" in seg_unq:
                splits_added = 0
                for p_idx, ch in enumerate(seg_unq):
                    if ch == ")" and p_idx + 1 < len(seg_unq) and seg_unq[p_idx + 1] != ")":
                        seg_variants.append(seg_unq[:p_idx])
                        seg_variants.append(seg_unq[: p_idx + 1])
                        splits_added += 1
                        if splits_added >= 16:
                            break
            for sv in seg_variants:
                sv_trimmed = _trim_badge_token_trailers(sv)
                sv_no_ext = re.sub(r"\.(?:svg|png|json|gif)$", "", sv_trimmed, flags=re.I)
                for seg_cand in (sv_no_ext, sv):
                    if "-" in seg_cand:
                        tail = seg_cand.rsplit("-", 1)[-1]
                        tail_norm = re.sub(
                            r"\.(?:svg|png|json|gif)$",
                            "",
                            _trim_badge_token_trailers(tail),
                            flags=re.I,
                        )
                        if tail_norm not in seen_tails:
                            seen_tails.add(tail_norm)
                            bad = _check_badge_token(tail_norm)
                            if bad:
                                errors.append(f"profile/README.md: shields badge uses {bad}")
        path_unq = _unquote_stable(sp.path).replace("\\", "/")
        path_no_ext = re.sub(r"\.(?:svg|png|json|gif)$", "", path_unq.rstrip("/"), flags=re.I).rstrip("/")
        for m in re.finditer(r"(?:#|%23)([0-9a-fA-F]{3,8})(?![0-9a-fA-F])", path_no_ext, re.I):
            bad = _check_badge_token(m.group(1))
            if bad:
                errors.append(f"profile/README.md: shields badge uses {bad}")
        qs = parse_qs(sp.query, keep_blank_values=True)
        for qk, qvals in qs.items():
            if qk.lower() in _BADGE_COLOR_PARAMS:
                for qv in qvals:
                    bad = _check_badge_token(qv)
                    if bad:
                        errors.append(f"profile/README.md: shields badge {qk} uses {bad}")
            for qv in qvals:
                for cand_q in (qv, _unquote_stable(qv)):
                    if _SHIELDS_HOST_RE.search(cand_q):
                        for nested in _extract_shields_urls(cand_q):
                            nested_clean = re.sub(r"[\t\r\n]+", "", html.unescape(nested))
                            if nested_clean in queued:
                                continue
                            if len(queued) >= max_urls:
                                if not limit_hit:
                                    limit_hit = True
                                    errors.append(f"profile/README.md: shields badge exceeds nested URL limit ({max_urls})")
                                continue
                            queued.add(nested_clean)
                            queue.append(nested_clean)
    return errors


def _check_readme(root: Path, assets: Path, svg_dims: dict[str, tuple[float, float]]) -> list[str]:
    errors: list[str] = []
    readme = root / "profile" / "README.md"
    raw, err = _read_contained_bytes(readme, root, "profile/README.md")
    if err is not None or raw is None:
        return [err or "profile/README.md: missing"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"profile/README.md: invalid UTF-8 ({exc})"]
    unesc = html.unescape(text)
    unq = _unquote_stable(unesc)
    if "automa-test" in text.casefold() or "automa-test" in unesc.casefold():
        errors.append("profile/README.md: forbidden legacy AUTOMA-TEST string")
    if _STALE_EXT_LOCKUP_RE.search(text) or _STALE_EXT_LOCKUP_RE.search(unq):
        errors.append("profile/README.md: stale external AutomatestHQ/shaft lockup URL")
    for err_msg in _scan_text_hexes("profile/README.md", text, BANNED_CSS_HEXES):
        errors.append(err_msg)
    if unesc != text:
        for err_msg in _scan_text_hexes("profile/README.md", unesc, BANNED_CSS_HEXES):
            if err_msg not in errors:
                errors.append(err_msg)
    unesc_shields = html.unescape(_TAB_ENTITY_RE.sub("", text))
    seen_shields: set[str] = set()
    shields_candidates: list[str] = []
    for src_s in (text, unesc, unesc_shields):
        shields_candidates.extend(_extract_shields_urls(src_s))
    for src_s in (unesc, unesc_shields):
        for am in re.finditer(r"""\b(?:src|href|srcset)\s*=\s*(?:"([^"]*)"|'([^']*)')""", src_s, re.I):
            is_srcset = am.group(0).lower().startswith("srcset")
            aval = am.group(1) if am.group(1) is not None else am.group(2)
            aval_clean = aval if is_srcset else re.sub(r"[\t\r\n]+", "", aval)
            if "img.shields.io" in aval_clean.lower():
                shields_candidates.extend(
                    c.strip().split()[0] if is_srcset else c.strip()
                    for c in (aval_clean.split(",") if is_srcset else [aval_clean])
                    if "img.shields.io" in c.lower()
                )
        for lm in re.finditer(r"<((?:https?:)?//(?:www\.)?img\.shields\.io\.?/[^>]*)>", src_s, re.I):
            shields_candidates.append(lm.group(1).strip())
    for url in shields_candidates:
        if url not in seen_shields:
            seen_shields.add(url)
            errors.extend(_check_shields_url(url))

    stripped_html, unclosed_comment = _strip_html_comments(text)
    if unclosed_comment:
        errors.append("profile/README.md: unclosed HTML comment")
    prose = _strip_invisible_format(_EXT_URL_RE.sub("", html.unescape(stripped_html)))
    prose_ext = _ProseExtractor()
    prose_ext.feed(_EXT_URL_RE.sub("", stripped_html))
    prose_ext.close()
    prose_plain = _strip_invisible_format("".join(prose_ext.parts))
    for name in REQUIRED_TITLE_CASE:
        if not re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", prose_plain):
            errors.append(f"profile/README.md: missing Space-Separated Title Case name {name!r}")
    for bad in FORBIDDEN_PASCAL_CASE:
        if bad in prose or bad in prose_plain:
            errors.append(f"profile/README.md: legacy PascalCase product name {bad!r}")

    seen_raw: set[tuple[str, str]] = set()
    for src_s in (unesc, unq) if unq != unesc else (unesc,):
        for m in _RAW_ASSET_URL_RE.finditer(src_s):
            ref, rel = m.group(1), _unquote_stable(m.group(2))
            if (ref, rel) in seen_raw:
                continue
            seen_raw.add((ref, rel))
            if ref != "main":
                errors.append(f"profile/README.md: raw asset URL uses non-main ref {ref!r} for {rel}")
            if _resolve_asset_ref(rel, assets, root) is None:
                errors.append(f"profile/README.md: broken or escaped raw asset reference {rel}")
    seen_local: set[str] = set()
    local_unesc = _EXT_URL_RE.sub("", unesc)
    local_unq = _unquote_stable(local_unesc)
    for src_s in (local_unesc, local_unq) if local_unq != local_unesc else (local_unesc,):
        for m in _LOCAL_ASSET_RE.finditer(src_s):
            rel = _unquote_stable(m.group(1))
            if rel in seen_local:
                continue
            seen_local.add(rel)
            if _resolve_asset_ref(rel, assets, root) is None:
                errors.append(f"profile/README.md: broken or escaped local asset reference {rel}")

    pic_parser = _PictureParser()
    pic_parser.feed(stripped_html)
    pic_parser.close()
    if pic_parser.unclosed:
        errors.append("profile/README.md: unclosed <picture> tag")
    if pic_parser.unclosed_a:
        errors.append("profile/README.md: unclosed <a> tag")

    for md_img in _MD_IMAGE_RE.finditer(stripped_html):
        md_target = (md_img.group(1) or md_img.group(2) or "").strip()
        md_sp = _safe_urlsplit(md_target)
        md_frag = md_sp.fragment if md_sp is not None else ""
        md_asset = _extract_svg_name_from_ref(md_target)
        if md_asset is not None or md_frag in _GH_MODE_FRAGMENTS:
            errors.append(
                f"profile/README.md: Markdown image syntax {md_target!r} cannot enforce Zero-CLS width/height; use HTML <img> with explicit integer width/height"
            )

    picture_shaft_pair = False
    for pic in pic_parser.pictures:
        imgs: list[dict[str, str]] = pic["imgs"]  # type: ignore[assignment]
        sources: list[str] = pic["sources"]  # type: ignore[assignment]
        source_attrs: list[dict[str, str]] = pic.get("source_attrs", [])  # type: ignore[assignment]
        pic_parent_href: str | None = pic.get("parent_href")  # type: ignore[assignment]
        if pic_parent_href is not None:
            if _UNSAFE_HREF_SCHEME_RE.match(pic_parent_href):
                errors.append(f"profile/README.md: unsafe href scheme on <a> wrapping <picture>: {pic_parent_href!r}")
            p_sp = _safe_urlsplit(pic_parent_href.strip())
            if p_sp is None:
                errors.append(f"profile/README.md: malformed <a> href wrapping <picture>: {pic_parent_href!r}")
            elif p_sp.fragment in _GH_MODE_FRAGMENTS:
                errors.append(f"profile/README.md: <picture> must not be wrapped in #{p_sp.fragment} <a>")
        for sattr in source_attrs:
            media_val = sattr.get("media", "").strip().lower()
            for cand in sattr.get("srcset", "").split(","):
                ss_tok = cand.strip().split()[0] if cand.strip() else ""
                ss_sp = _safe_urlsplit(ss_tok)
                if ss_sp is None:
                    errors.append(f"profile/README.md: malformed <source> srcset URL {ss_tok!r}")
                    continue
                if ss_sp.fragment in _GH_MODE_FRAGMENTS:
                    errors.append(f"profile/README.md: <picture> <source> must not mix #{ss_sp.fragment} with <picture>")
                s_dual = _dual_theme_split(_extract_svg_name_from_ref(ss_tok))
                if s_dual is not None:
                    _, s_theme = s_dual
                    expected_media = f"prefers-color-scheme: {s_theme}"
                    if expected_media not in re.sub(r"\s+", " ", media_val):
                        errors.append(
                            f"profile/README.md: <picture> <source> for {s_theme} asset {ss_tok!r} must declare media '({expected_media})'"
                        )
        if not imgs:
            errors.append("profile/README.md: <picture> missing fallback <img>")
            continue
        for img in imgs:
            if not img.get("alt", "").strip():
                errors.append(f"profile/README.md: <picture> <img> {img.get('src', '')!r} missing non-empty alt attribute")
            img_sp = _safe_urlsplit(img.get("src", "").strip())
            if img_sp is None:
                errors.append(f"profile/README.md: malformed <picture> <img> src {img.get('src', '')!r}")
            elif img_sp.fragment in _GH_MODE_FRAGMENTS:
                errors.append(f"profile/README.md: <picture> <img> must not mix #{img_sp.fragment} with <picture>")
            w_s = img.get("width", "").strip()
            h_s = img.get("height", "").strip()
            if not _POS_INT_RE.match(w_s) or not _POS_INT_RE.match(h_s) or len(w_s) > 9 or len(h_s) > 9:
                errors.append(f"profile/README.md: <picture> <img> must have positive integer width/height, got {w_s!r}x{h_s!r}")
                continue
            iw, ih = int(w_s), int(h_s)
            img_ratio = iw / ih
            src_name = _extract_svg_name_from_ref(img.get("src", ""))
            checked_svgs: list[str] = []
            if src_name and src_name in svg_dims:
                checked_svgs.append(src_name)
            srcset_vals = list(sources)
            if img.get("srcset"):
                srcset_vals.append(img["srcset"])
            for ss in srcset_vals:
                for cand in ss.split(","):
                    ss_tok = cand.strip().split()[0] if cand.strip() else ""
                    ss_name = _extract_svg_name_from_ref(ss_tok)
                    if ss_name and ss_name in svg_dims and ss_name not in checked_svgs:
                        checked_svgs.append(ss_name)
            if not checked_svgs:
                errors.append(f"profile/README.md: <picture> <img> src {img.get('src', '')!r} does not resolve to known SVG lockup")
                continue
            if "shaft-lockup-light.svg" in checked_svgs and "shaft-lockup-dark.svg" in checked_svgs:
                picture_shaft_pair = True
            for sname in checked_svgs:
                sw, sh = svg_dims[sname]
                svg_ratio = sw / sh
                if abs(img_ratio - svg_ratio) / svg_ratio > 0.02:
                    errors.append(
                        f"profile/README.md: <picture> <img> {iw}x{ih} ratio {img_ratio:.4f} mismatches {sname} ratio {svg_ratio:.4f}"
                    )

    standalone_pairs: dict[str, dict[str, list[tuple[int, int] | None]]] = {}
    for img, parent_href in pic_parser.standalone_imgs:
        src = img.get("src", "").strip()
        src_sp = _safe_urlsplit(src)
        if src_sp is None:
            errors.append(f"profile/README.md: malformed <img> src URL {src!r}")
            continue
        src_frag = src_sp.fragment
        href_frag = ""
        href_asset: str | None = None
        if parent_href is not None:
            p_href = parent_href.strip()
            if _UNSAFE_HREF_SCHEME_RE.match(p_href):
                errors.append(f"profile/README.md: unsafe href scheme on <a> wrapping <img>: {p_href!r}")
            href_sp = _safe_urlsplit(p_href)
            if href_sp is None:
                errors.append(f"profile/README.md: malformed <a> href URL {p_href!r}")
            else:
                href_frag = href_sp.fragment
                href_asset = _extract_svg_name_from_ref(p_href)
        asset_name = _extract_svg_name_from_ref(src)
        srcset_assets: list[str] = []
        if img.get("srcset"):
            for cand in img["srcset"].split(","):
                ss_tok = cand.strip().split()[0] if cand.strip() else ""
                ss_name = _extract_svg_name_from_ref(ss_tok)
                if ss_name and ss_name not in srcset_assets:
                    srcset_assets.append(ss_name)
        is_gh_mode = src_frag in _GH_MODE_FRAGMENTS or href_frag in _GH_MODE_FRAGMENTS
        if asset_name is None and not srcset_assets and not is_gh_mode:
            continue

        w_s = img.get("width", "").strip()
        h_s = img.get("height", "").strip()
        dims_pair: tuple[int, int] | None = None
        if not _POS_INT_RE.match(w_s) or not _POS_INT_RE.match(h_s) or len(w_s) > 9 or len(h_s) > 9:
            errors.append(
                f"profile/README.md: Zero-CLS <img> {src!r} must have positive integer width/height, got {w_s!r}x{h_s!r}"
            )
        else:
            iw, ih = int(w_s), int(h_s)
            dims_pair = (iw, ih)
            checked_assets = ([asset_name] if asset_name else []) + [a for a in srcset_assets if a != asset_name]
            for aname in checked_assets:
                if aname in svg_dims:
                    mw, mh = svg_dims[aname]
                    img_ratio = iw / ih
                    asset_ratio = mw / mh
                    if abs(img_ratio - asset_ratio) / asset_ratio > 0.02:
                        errors.append(
                            f"profile/README.md: Zero-CLS <img> {iw}x{ih} ratio {img_ratio:.4f} mismatches {aname} ratio {asset_ratio:.4f}"
                        )

        if not img.get("alt", "").strip():
            errors.append(f"profile/README.md: Zero-CLS <img> {src!r} missing non-empty alt attribute")

        dual = _dual_theme_split(asset_name)
        if dual is not None:
            stem, theme = dual
            expected_frag = f"gh-{theme}-mode-only"
            if src_frag != expected_frag:
                errors.append(
                    f"profile/README.md: dual-theme <img> {asset_name} must use fragment #{expected_frag}, got #{src_frag or '<none>'}"
                )
            if parent_href is not None:
                if href_frag != expected_frag:
                    errors.append(
                        f"profile/README.md: enclosing <a> for {asset_name} must use fragment #{expected_frag}, got #{href_frag or '<none>'}"
                    )
                href_dual = _dual_theme_split(href_asset)
                if href_dual is not None and href_dual[1] != theme:
                    errors.append(
                        f"profile/README.md: enclosing <a> target {href_asset} theme ({href_dual[1]}) mismatches <img> {asset_name} ({theme})"
                    )
            standalone_pairs.setdefault(stem, {}).setdefault(theme, []).append(dims_pair)
        elif is_gh_mode and parent_href is not None and src_frag != href_frag:
            errors.append(
                f"profile/README.md: mismatched #gh-*-mode-only fragments between <a> (#{href_frag or '<none>'}) and <img> (#{src_frag or '<none>'})"
            )

    for stem, by_theme in sorted(standalone_pairs.items()):
        if "light" not in by_theme:
            errors.append(f"profile/README.md: dual-theme #gh-*-mode-only pair for {stem} missing light variant")
        if "dark" not in by_theme:
            errors.append(f"profile/README.md: dual-theme #gh-*-mode-only pair for {stem} missing dark variant")
        if "light" in by_theme and "dark" in by_theme:
            light_dims = by_theme["light"]
            dark_dims = by_theme["dark"]
            if len(light_dims) != len(dark_dims):
                errors.append(
                    f"profile/README.md: dual-theme #gh-*-mode-only pair for {stem} count mismatch (light={len(light_dims)}, dark={len(dark_dims)})"
                )
            elif all(d is not None for d in light_dims + dark_dims) and light_dims != dark_dims:
                errors.append(
                    f"profile/README.md: Zero-CLS light/dark dimension mismatch for {stem} (light={light_dims}, dark={dark_dims})"
                )

    shaft_standalone = standalone_pairs.get("shaft-lockup.svg", {})
    has_standalone_shaft_pair = "light" in shaft_standalone and "dark" in shaft_standalone
    if not picture_shaft_pair and not has_standalone_shaft_pair:
        errors.append(
            "profile/README.md: missing dual-theme SHAFT Engine lockup pair (shaft-lockup-light.svg + shaft-lockup-dark.svg)"
        )
    return errors


def check_repo(root: Path) -> list[str]:
    profile = root / "profile"
    assets = profile / "assets"
    if _has_parent_symlink(assets, root) or not assets.is_dir() or not assets.resolve().is_relative_to(root.resolve()):
        return ["profile/assets: missing, symlink, or escapes repo root"]
    errors: list[str] = []
    for entry in sorted(assets.rglob("*")):
        if entry.is_symlink():
            errors.append(f"profile/assets/{entry.relative_to(assets).as_posix()}: unexpected symlink")
    found_svgs = sorted(
        p.relative_to(assets).as_posix()
        for p in assets.rglob("*")
        if (p.suffix.lower() == ".svg" or p.name.lower() == ".svg") and not p.is_symlink()
    )
    if found_svgs != sorted(WIDE_LOCKUPS):
        errors.append(f"profile/assets: SVG set {found_svgs} != {sorted(WIDE_LOCKUPS)}")
    svg_dims: dict[str, tuple[float, float]] = {}
    for fname, (product, aria) in sorted(WIDE_LOCKUPS.items()):
        raw, err = _read_contained_bytes(assets / fname, root, f"profile/assets/{fname}")
        if err is not None or raw is None:
            errors.append(err or f"profile/assets/{fname}: missing")
            continue
        svg_errs, dims = _check_svg(f"profile/assets/{fname}", raw, product, aria, "dark" in fname)
        errors.extend(svg_errs)
        expected_sha = WIDE_LOCKUP_SHA256.get(fname)
        if expected_sha is None:
            errors.append(f"profile/assets/{fname}: missing canonical lockup sha256 pin")
        else:
            got_sha = hashlib.sha256(raw).hexdigest()
            if got_sha != expected_sha:
                errors.append(f"profile/assets/{fname}: lockup sha256 {got_sha[:12]} != canonical {expected_sha[:12]}")
        if dims is not None and dims[0] > 0 and dims[1] > 0:
            svg_dims[fname] = dims
    for raster_path in sorted(
        p for p in assets.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() in {".gif", ".png", ".webp"}
    ):
        rel_key = raster_path.relative_to(assets).as_posix()
        r_raw, r_err = _read_contained_bytes(raster_path, root, f"profile/assets/{rel_key}")
        if r_err is not None or r_raw is None:
            errors.append(r_err or f"profile/assets/{rel_key}: unreadable")
            continue
        r_errs, r_dims = _read_raster_dims(r_raw, raster_path.suffix, f"profile/assets/{rel_key}")
        errors.extend(r_errs)
        if r_dims is not None:
            svg_dims[rel_key] = r_dims
    errors.extend(_check_fonts(root, assets))
    errors.extend(_check_readme(root, assets, svg_dims))
    return errors


def check_brain_parity(root: Path, brain_dir: Path) -> list[str]:
    """Verify byte-for-byte SHA-256 parity with AutomatestHQ/automatest-brain lockups, fonts, and caliber-v2.json."""
    errors: list[str] = []
    if not brain_dir.is_dir():
        return [f"brain-dir: missing directory {brain_dir}"]
    assets = root / "profile" / "assets"
    for fname in sorted(WIDE_LOCKUPS):
        local_raw, l_err = _read_contained_bytes(assets / fname, root, f"profile/assets/{fname}")
        brain_raw, b_err = _read_contained_bytes(
            brain_dir / "brand" / "caliber-v2" / "lockups" / fname,
            brain_dir,
            f"brain/brand/caliber-v2/lockups/{fname}",
        )
        if l_err:
            errors.append(l_err)
            continue
        if b_err or local_raw is None or brain_raw is None:
            errors.append(b_err or f"brain/brand/caliber-v2/lockups/{fname}: missing")
            continue
        l_sha = hashlib.sha256(local_raw).hexdigest()
        b_sha = hashlib.sha256(brain_raw).hexdigest()
        if l_sha != b_sha:
            errors.append(f"brain parity: profile/assets/{fname} sha256 {l_sha[:12]} != brain {b_sha[:12]}")

    font_files = sorted(
        set(CALIBER_FONTS_EXPECTED) | set(CALIBER_TTFS_EXPECTED) | {"caliber-duo.css", "caliber-duo-font-manifest.json"}
    )
    for fname in font_files:
        local_raw, l_err = _read_contained_bytes(assets / "fonts" / fname, root, f"profile/assets/fonts/{fname}")
        brain_raw, b_err = _read_contained_bytes(
            brain_dir / "brand" / "caliber-v2" / "fonts" / fname,
            brain_dir,
            f"brain/brand/caliber-v2/fonts/{fname}",
        )
        if l_err:
            errors.append(l_err)
            continue
        if b_err or local_raw is None or brain_raw is None:
            errors.append(b_err or f"brain/brand/caliber-v2/fonts/{fname}: missing")
            continue
        l_sha = hashlib.sha256(local_raw).hexdigest()
        b_sha = hashlib.sha256(brain_raw).hexdigest()
        if l_sha != b_sha:
            errors.append(f"brain parity: profile/assets/fonts/{fname} sha256 {l_sha[:12]} != brain {b_sha[:12]}")

    spec_raw, s_err = _read_contained_bytes(
        brain_dir / "brand" / "automatest" / "caliber-v2.json",
        brain_dir,
        "brain/brand/automatest/caliber-v2.json",
    )
    if s_err or spec_raw is None:
        errors.append(s_err or "brain/brand/automatest/caliber-v2.json: missing")
        return errors
    try:
        spec = json.loads(spec_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return errors + [f"brain/brand/automatest/caliber-v2.json: unreadable ({exc})"]
    partition = spec.get("color_partition_law") if isinstance(spec, dict) else None
    if not isinstance(partition, dict):
        return errors + ["brain/brand/automatest/caliber-v2.json: missing color_partition_law"]
    partition_errs: list[str] = []
    for key in ("shaft_forbidden_hexes", "automatest_forbidden_hexes", "legacy_forbidden_hexes"):
        if not isinstance(partition.get(key), list):
            partition_errs.append(f"brain/brand/automatest/caliber-v2.json: {key} must be a list")
    if partition_errs:
        return errors + partition_errs
    shaft_forb = {str(x).upper() for x in partition["shaft_forbidden_hexes"]}
    if not {"#C4162A", "#526378"}.issubset(shaft_forb):
        errors.append(f"brain parity: caliber-v2.json shaft_forbidden_hexes missing #C4162A/#526378 ({sorted(shaft_forb)})")
    auto_forb = {str(x).upper() for x in partition["automatest_forbidden_hexes"]}
    if not {"#526378", "#474747"}.issubset(auto_forb):
        errors.append(f"brain parity: caliber-v2.json automatest_forbidden_hexes missing #526378/#474747 ({sorted(auto_forb)})")
    legacy_forb = frozenset(str(x).upper() for x in partition["legacy_forbidden_hexes"])
    missing_legacy = sorted(legacy_forb - BANNED_LEGACY_HEXES)
    if missing_legacy:
        errors.append(f"brain parity: BANNED_LEGACY_HEXES missing caliber-v2.json entries {missing_legacy}")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument(
        "--brain-dir",
        type=Path,
        default=None,
        help="Optional local AutomatestHQ/automatest-brain checkout to verify live SHA-256 & caliber-v2.json parity.",
    )
    args = ap.parse_args()
    repo_root = args.root.resolve()
    errors = check_repo(repo_root)
    if args.brain_dir is not None:
        errors.extend(check_brain_parity(repo_root, args.brain_dir.resolve()))
    if errors:
        print(f"BRAND_ASSETS_FAIL ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    parity = "brain parity verified" if args.brain_dir is not None else "brain parity skipped; pass --brain-dir"
    print(
        f"BRAND_ASSETS_PASS: Caliber v2.1 / Caliber Duo v1.0.0 lockups, 4-WOFF2 + 4-TTF suite, manifest/CSS & profile/README.md verified ({parity})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
