#!/usr/bin/env python3
"""Validate ShaftHQ/.github rulesets, pinned Node 24 workflow actions, and org community health defaults."""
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
from urllib.parse import urlsplit

PINNED_ACTION_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
DOCKER_PINNED_RE = re.compile(r"^docker://[^\s@]+@sha256:[0-9a-f]{64}$")
DEPRECATED_NODE_COMMENT_RE = re.compile(r"\bnode(?:\.js)?\s*(?:12|16|20)\b", re.IGNORECASE)
FLOW_USES_RE = re.compile(r"(?:^|[{,\s])['\"]?uses['\"]?\s*:\s*(['\"]?)([^'\"}\],\s]+)\1")
UNTRUSTED_RUN_EXPR_RE = re.compile(
    r"\b(?:github\s*(?:\.\s*event|\[\s*['\"]event['\"]\s*\])"
    r"|github\s*(?:\.\s*head_ref|\[\s*['\"]head_ref['\"]\s*\])"
    r"|github\s*(?:\.\s*ref_name|\[\s*['\"]ref_name['\"]\s*\])"
    r"|inputs\s*(?:\.|\[)"
    r"|tojson\s*\(\s*(?:github|inputs)\s*\))",
    re.IGNORECASE,
)
FORBIDDEN_MAIN_EXCLUDES = frozenset({"refs/heads/main", "~DEFAULT_BRANCH", "refs/heads/*", "*", "~ALL"})
DEPENDABOT_PATH = ".github/dependabot.yml"

# Verified Node 24 commit SHAs for core GitHub Actions (fail-closed allowlist for core actions).
APPROVED_NODE24_CORE_ACTIONS: dict[str, frozenset[str]] = {
    "actions/checkout": frozenset({
        "3d3c42e5aac5ba805825da76410c181273ba90b1",  # v7.0.1, node24
    }),
    "actions/setup-python": frozenset({
        "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",  # v7.1.0, node24
    }),
}

DEPRECATED_ACTION_SHAS: dict[str, str] = {
    "actions/checkout@11d5960a326750d5838078e36cf38b85af677262": "actions/checkout v4 (Node 20)",
    "actions/checkout@b4ffde65f46336ab88eb53be808477a3936bae11": "actions/checkout v4 (Node 20)",
    "actions/checkout@692973e3d937129bcbf40652eb9f2f61becf3332": "actions/checkout v4 (Node 20)",
    "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065": "actions/setup-python v5 (Node 20)",
    "actions/setup-python@0b93645e9fea7318ecaed2b359559ac225c90a2b": "actions/setup-python v5 (Node 20)",
    "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1": "actions/setup-python v5 (Node 20)",
}

ALLOWED_RULESET_TARGETS = frozenset({"branch", "tag", "push"})
ALLOWED_RULESET_ENFORCEMENTS = frozenset({"active", "evaluate", "disabled"})
ALLOWED_RULE_TYPES = frozenset({
    "branch_name_pattern",
    "commit_author_email_pattern",
    "commit_message_pattern",
    "committer_email_pattern",
    "creation",
    "deletion",
    "merge_queue",
    "non_fast_forward",
    "pull_request",
    "required_deployments",
    "required_linear_history",
    "required_signatures",
    "required_status_checks",
    "tag_name_pattern",
    "update",
    "workflows",
})

REQUIRED_COMMUNITY_HEALTH_FILES = (
    "SECURITY.md",
    "SUPPORT.md",
    "CODE_OF_CONDUCT.md",
)

PULL_REQUEST_TEMPLATE_PATH = ".github/PULL_REQUEST_TEMPLATE.md"
ISSUE_TEMPLATE_DIR = ".github/ISSUE_TEMPLATE"

REQUIRED_ISSUE_CONFIG_URLS = (
    "https://github.com/AutomatestHQ/shaft/issues",
    "https://github.com/ShaftHQ/shafthq.github.io/issues",
    "https://docs.automatest.org/",
    "https://github.com/AutomatestHQ/shaft/security/advisories/new",
)

ALLOWED_ISSUE_FORM_TYPES = frozenset({
    "markdown",
    "textarea",
    "input",
    "dropdown",
    "checkboxes",
})

FORBIDDEN_LEGACY_BRAND_NAMES = (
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

CLOSING_VERB_NUMERIC_ISSUE_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*[*_`~(\s]*"
    r"(?:(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#\d+|https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:issues|pull)/\d+)\b",
    re.IGNORECASE,
)

MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
MD_REF_DEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)")
MD_AUTOLINK_RE = re.compile(r"<((?:https?|mailto|javascript|vbscript|data|file):[^>\s]+)>", re.IGNORECASE)
RAW_URL_RE = re.compile(r"https?://[^\s)>'\"]+", re.IGNORECASE)
DISALLOWED_LINK_SCHEME_RE = re.compile(r"^(?:http|javascript|vbscript|data|file):", re.IGNORECASE)

FORBIDDEN_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("local home path", re.compile(r"(?:^|[\s'\"(`:=]|file://)(?:/home/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+)(?:/|\b)")),
    ("Windows user path", re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+")),
    ("private holdout marker", re.compile(r"\b(?:ChaosGauge-private|gauge-holdouts|opaque_receipt\.json)\b")),
)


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


def _split_yaml_comment(line: str) -> tuple[str, str]:
    in_single = False
    in_double = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_single:
            if ch == "'":
                if i + 1 < n and line[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
        elif in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
        else:
            if ch == "'":
                in_single = True
            elif ch == '"':
                in_double = True
            elif ch == "#" and (i == 0 or line[i - 1].isspace()):
                return line[:i].rstrip(), line[i:]
        i += 1
    return line.rstrip(), ""


def _split_yaml_kv(stripped: str) -> tuple[str, str] | None:
    """Split a YAML mapping line 'key: value', supporting unquoted, single-quoted, or double-quoted keys."""
    s = stripped.strip()
    if not s:
        return None
    if s[0] in ("'", '"'):
        q = s[0]
        i = 1
        n = len(s)
        while i < n:
            ch = s[i]
            if q == "'" and ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    i += 2
                    continue
                break
            if q == '"':
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    break
            i += 1
        if i >= n or s[i] != q:
            return None
        rest = s[i + 1 :].lstrip()
        if not rest.startswith(":"):
            return None
        if len(rest) > 1 and not rest[1].isspace():
            return None
        key = _unquote_yaml_scalar(s[: i + 1])
        return key, rest[1:].strip()
    m = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?:\s+(.*)|\s*)$", s)
    if not m:
        return None
    return m.group(1), (m.group(2) or "").strip()


def _is_block_scalar_header(stripped: str) -> bool:
    kv = _split_yaml_kv(stripped)
    if kv is None:
        return False
    _, rhs = kv
    return bool(re.match(r"^[|>](?:[+-]?\d*|\d+[+-]?)$", rhs))


def _split_flow_items(flow: str) -> tuple[list[str], bool]:
    """Split top-level comma-separated items inside flow '[...]' or '{...}', returning (items, balanced)."""
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    i = 0
    n = len(flow)
    while i < n:
        ch = flow[i]
        if quote is not None:
            buf.append(ch)
            if quote == "'" and ch == "'":
                if i + 1 < n and flow[i + 1] == "'":
                    buf.append(flow[i + 1])
                    i += 2
                    continue
                quote = None
            elif quote == '"':
                if ch == "\\" and i + 1 < n:
                    buf.append(flow[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in "[{":
            depth += 1
            buf.append(ch)
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                return [], False
            buf.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quote is not None or depth != 0:
        return [], False
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items, True


def _validate_flow_step_obj(obj_str: str, comment: str, label: str, lineno: int, errors: list[str]) -> None:
    s = obj_str.strip()
    if not (s.startswith("{") and s.endswith("}")):
        errors.append(f"{label}:{lineno}: unsupported flow-style step syntax '{s}'")
        return
    entries, balanced = _split_flow_items(s[1:-1])
    if not balanced:
        errors.append(f"{label}:{lineno}: unbalanced or multiline flow-style step mapping '{s}'")
        return
    seen_keys: set[str] = set()
    checkout_seen = False
    persist_false = False
    for entry in entries:
        kv = _split_yaml_kv(entry)
        if kv is None:
            continue
        ek, ev = kv
        if ek in seen_keys:
            errors.append(f"{label}:{lineno}: duplicate step key '{ek}' in flow-style step")
        seen_keys.add(ek)
        if ek == "uses":
            act = _validate_action_ref(_unquote_yaml_scalar(ev), comment, label, lineno, errors)
            if act == "actions/checkout":
                checkout_seen = True
        elif ek == "run":
            _scan_run_expressions(_unquote_yaml_scalar(ev), label, lineno, errors)
        elif ek == "with":
            if ev.startswith("{") and ev.endswith("}"):
                w_entries, w_bal = _split_flow_items(ev[1:-1])
                if not w_bal:
                    errors.append(f"{label}:{lineno}: unbalanced flow-style 'with:' mapping")
                    continue
                w_seen: set[str] = set()
                for we in w_entries:
                    wkv = _split_yaml_kv(we)
                    if wkv:
                        if wkv[0] in w_seen:
                            errors.append(f"{label}:{lineno}: duplicate 'with' key '{wkv[0]}'")
                        w_seen.add(wkv[0])
                        if wkv[0] == "persist-credentials":
                            persist_false = _unquote_yaml_scalar(wkv[1]).lower() == "false"
                        elif wkv[0] == "script":
                            _scan_run_expressions(_unquote_yaml_scalar(wkv[1]), label, lineno, errors)
            else:
                errors.append(f"{label}:{lineno}: unsupported flow-style 'with:' value '{ev}'")
    if checkout_seen and not persist_false:
        errors.append(f"{label}:{lineno}: actions/checkout must set `persist-credentials: false`")


def _validate_flow_steps_seq(rhs: str, comment: str, label: str, lineno: int, errors: list[str]) -> None:
    s = rhs.strip()
    if not (s.startswith("[") and s.endswith("]")):
        errors.append(f"{label}:{lineno}: multiline or malformed flow-style `steps:` is not supported")
        return
    items, balanced = _split_flow_items(s[1:-1])
    if not balanced:
        errors.append(f"{label}:{lineno}: unbalanced flow-style `steps:` sequence")
        return
    for item in items:
        _validate_flow_step_obj(item, comment, label, lineno, errors)


def _validate_action_ref(action_ref: str, comment: str, label: str, lineno: int, errors: list[str]) -> str | None:
    if action_ref.startswith("./"):
        return None
    if action_ref.startswith("docker://"):
        if not DOCKER_PINNED_RE.match(action_ref):
            errors.append(
                f"{label}:{lineno}: unpinned docker action '{action_ref}' (must pin to '@sha256:<64-hex>')"
            )
        return None
    if not PINNED_ACTION_RE.match(action_ref):
        errors.append(
            f"{label}:{lineno}: unpinned action '{action_ref}' (must pin to 40-char lowercase commit SHA)"
        )
        return None
    action_name, sha = action_ref.split("@", 1)
    if action_ref in DEPRECATED_ACTION_SHAS:
        errors.append(
            f"{label}:{lineno}: deprecated Node 20 action pin '{action_ref}' ({DEPRECATED_ACTION_SHAS[action_ref]})"
        )
    elif action_name in APPROVED_NODE24_CORE_ACTIONS and sha not in APPROVED_NODE24_CORE_ACTIONS[action_name]:
        errors.append(
            f"{label}:{lineno}: unapproved or non-Node24 commit SHA for '{action_name}' ('{sha}')"
        )
    if DEPRECATED_NODE_COMMENT_RE.search(comment):
        errors.append(
            f"{label}:{lineno}: action '{action_ref}' references deprecated Node runtime in comment '{comment.strip()}'"
        )
    return action_name


def _load_json_no_dup_keys(text: str) -> Any:
    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"duplicate JSON key {k!r}")
            obj[k] = v
        return obj

    return json.loads(text, object_pairs_hook=_hook)


def _scan_leaks(text: str, label: str, errors: list[str]) -> None:
    for leak_name, pat in FORBIDDEN_LEAK_PATTERNS:
        if pat.search(text):
            errors.append(f"{label}: contains forbidden {leak_name}")


def _iter_gha_expressions(script_text: str) -> list[str]:
    """Quote-aware scanner for GitHub Actions '${{ ... }}' expressions (handles '}}' inside single quotes)."""
    exprs: list[str] = []
    i = 0
    n = len(script_text)
    while i < n:
        start = script_text.find("${{", i)
        if start == -1:
            break
        j = start + 3
        in_single = False
        found_end = -1
        while j < n:
            ch = script_text[j]
            if in_single:
                if ch == "'":
                    if j + 1 < n and script_text[j + 1] == "'":
                        j += 2
                        continue
                    in_single = False
                j += 1
                continue
            if ch == "'":
                in_single = True
                j += 1
                continue
            if ch == "}" and j + 1 < n and script_text[j + 1] == "}":
                found_end = j
                break
            j += 1
        if found_end == -1:
            exprs.append(script_text[start + 3 :])
            break
        exprs.append(script_text[start + 3 : found_end])
        i = found_end + 2
    return exprs


def _scan_run_expressions(script_text: str, label: str, lineno: int, errors: list[str]) -> None:
    for expr in _iter_gha_expressions(script_text):
        if UNTRUSTED_RUN_EXPR_RE.search(expr):
            errors.append(
                f"{label}:{lineno}: unsafe shell interpolation '${{{{{expr.strip()}}}}}' in `run:` step (pass via `env:` instead)"
            )


def _validate_flow_permissions(rhs: str, label: str, lineno: int, scope: str, errors: list[str]) -> bool:
    if rhs == "{}":
        return True
    entries, balanced = _split_flow_items(rhs[1:-1])
    if not balanced or not entries:
        errors.append(f"{label}:{lineno}: malformed flow-style {scope} permissions '{rhs}'")
        return False
    valid = False
    for entry in entries:
        pkv = _split_yaml_kv(entry)
        if pkv is None:
            errors.append(f"{label}:{lineno}: invalid {scope} permission scope '{entry}'")
            return False
        pval = _unquote_yaml_scalar(pkv[1])
        if pval not in {"read", "none", "write"}:
            errors.append(f"{label}:{lineno}: invalid {scope} permission scope '{entry}'")
            return False
        if pval == "write":
            errors.append(f"{label}:{lineno}: {scope} permission must be least-privilege (no 'write': '{entry}')")
            return False
        valid = True
    return valid


def _parse_workflow(text: str, label: str) -> tuple[set[str], list[str]]:
    """Parse a GitHub Actions workflow without third-party YAML deps and return (job_contexts, errors)."""
    errors: list[str] = []
    _scan_leaks(text, label, errors)
    job_contexts: set[str] = set()
    lines = text.splitlines()

    has_top_permissions = False
    permissions_valid = False
    in_top_permissions = False
    in_on = False

    seen_jobs_key = False
    seen_job_ids: set[str] = set()
    in_jobs = False
    current_job_id: str | None = None
    current_job_display_name: str | None = None
    current_job_indent: int | None = None
    current_job_child_indent: int | None = None
    current_job_has_timeout = False
    current_job_has_steps = False
    in_job_permissions = False
    job_perm_indent = -1

    in_steps = False
    steps_key_indent = -1
    step_item_indent: int | None = None
    step_seen_keys: set[str] = set()
    step_with_seen_keys: set[str] = set()
    step_checkout_line: int | None = None
    step_in_with = False
    step_with_indent = -1
    step_with_child_indent: int | None = None
    step_persist_credentials_false = False

    block_scalar_parent_indent: int | None = None
    block_scalar_is_run = False
    block_scalar_start_line = 0
    block_scalar_buf: list[str] = []

    plain_run_indent: int | None = None
    plain_run_line = 0
    plain_run_buf: list[str] = []

    def _flush_block_scalar() -> None:
        nonlocal block_scalar_parent_indent, block_scalar_is_run, block_scalar_start_line, block_scalar_buf
        if block_scalar_is_run and block_scalar_buf:
            _scan_run_expressions("\n".join(block_scalar_buf), label, block_scalar_start_line, errors)
        block_scalar_parent_indent = None
        block_scalar_is_run = False
        block_scalar_start_line = 0
        block_scalar_buf = []

    def _flush_plain_run() -> None:
        nonlocal plain_run_indent, plain_run_line, plain_run_buf
        if plain_run_buf:
            _scan_run_expressions("\n".join(plain_run_buf), label, plain_run_line, errors)
        plain_run_indent = None
        plain_run_line = 0
        plain_run_buf = []

    def _finalize_step() -> None:
        nonlocal step_seen_keys, step_with_seen_keys, step_checkout_line, step_in_with, step_with_indent, step_with_child_indent
        nonlocal step_persist_credentials_false
        _flush_plain_run()
        if step_checkout_line is not None and not step_persist_credentials_false:
            errors.append(
                f"{label}:{step_checkout_line}: actions/checkout must set `persist-credentials: false`"
            )
        step_seen_keys = set()
        step_with_seen_keys = set()
        step_checkout_line = None
        step_in_with = False
        step_with_indent = -1
        step_with_child_indent = None
        step_persist_credentials_false = False

    def _finalize_job() -> None:
        nonlocal current_job_id, current_job_display_name, current_job_child_indent
        nonlocal current_job_has_timeout, current_job_has_steps, in_steps, steps_key_indent, step_item_indent
        nonlocal in_job_permissions, job_perm_indent
        _finalize_step()
        if current_job_id is not None:
            job_contexts.add(current_job_display_name or current_job_id)
            if not current_job_has_timeout:
                errors.append(f"{label}: job '{current_job_id}' missing positive integer `timeout-minutes`")
            if not current_job_has_steps:
                errors.append(f"{label}: job '{current_job_id}' has no steps")
        current_job_id = None
        current_job_display_name = None
        current_job_child_indent = None
        current_job_has_timeout = False
        current_job_has_steps = False
        in_job_permissions = False
        job_perm_indent = -1
        in_steps = False
        steps_key_indent = -1
        step_item_indent = None

    for lineno, raw_line in enumerate(lines, start=1):
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]:
            errors.append(f"{label}:{lineno}: tab indentation is invalid in YAML workflows")
            continue

        stripped_raw = raw_line.strip()
        indent_raw = len(raw_line) - len(raw_line.lstrip(" "))

        if block_scalar_parent_indent is not None:
            if not stripped_raw or indent_raw > block_scalar_parent_indent:
                if block_scalar_is_run:
                    block_scalar_buf.append(raw_line)
                continue
            _flush_block_scalar()

        if plain_run_indent is not None:
            if not stripped_raw or indent_raw > plain_run_indent:
                plain_run_buf.append(raw_line)
                continue
            _flush_plain_run()

        code, comment = _split_yaml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue
        indent = len(code) - len(code.lstrip(" "))

        if in_top_permissions and indent == 0:
            in_top_permissions = False
        if in_on and indent == 0:
            in_on = False

        if in_on and indent > 0:
            if re.search(r"\bpull_request_target\b", stripped):
                errors.append(f"{label}:{lineno}: forbidden high-risk trigger 'pull_request_target'")
            continue

        if in_top_permissions and indent > 0:
            pkv = _split_yaml_kv(stripped)
            if pkv is None or _unquote_yaml_scalar(pkv[1]) not in {"read", "none", "write"}:
                errors.append(f"{label}:{lineno}: invalid top-level permission scope '{stripped}'")
            elif _unquote_yaml_scalar(pkv[1]) == "write":
                errors.append(f"{label}:{lineno}: top-level permission must be least-privilege (no 'write': '{stripped}')")
            else:
                permissions_valid = True
            continue

        if indent == 0:
            top_kv = _split_yaml_kv(stripped)
            if top_kv is not None and top_kv[0] == "permissions":
                has_top_permissions = True
                rhs = _unquote_yaml_scalar(top_kv[1])
                if not rhs:
                    in_top_permissions = True
                elif rhs == "read-all" or rhs == "{}":
                    permissions_valid = True
                elif rhs.startswith("{") and rhs.endswith("}"):
                    if _validate_flow_permissions(rhs, label, lineno, "top-level", errors):
                        permissions_valid = True
                elif rhs == "write-all":
                    errors.append(f"{label}:{lineno}: forbidden `permissions: write-all`")
                else:
                    errors.append(f"{label}:{lineno}: unsupported top-level permissions value '{rhs}'")
                continue
            if top_kv is not None and top_kv[0] == "on":
                if not top_kv[1]:
                    in_on = True
                elif re.search(r"\bpull_request_target\b", top_kv[1]):
                    errors.append(f"{label}:{lineno}: forbidden high-risk trigger 'pull_request_target'")
                continue
            if top_kv is not None and top_kv[0] == "jobs":
                if seen_jobs_key:
                    errors.append(f"{label}:{lineno}: duplicate top-level 'jobs:' key")
                seen_jobs_key = True
                if top_kv[1]:
                    errors.append(f"{label}:{lineno}: flow-style top-level 'jobs:' is not allowed")
                else:
                    in_jobs = True
                continue
            elif in_jobs:
                _flush_block_scalar()
                _finalize_job()
                in_jobs = False

        if not in_jobs:
            if _is_block_scalar_header(stripped):
                block_scalar_parent_indent = indent
            continue

        if indent > 0 and (current_job_indent is None or indent == current_job_indent):
            jkv = _split_yaml_kv(stripped)
            if jkv is not None and re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", jkv[0]):
                if jkv[1]:
                    errors.append(
                        f"{label}:{lineno}: flow-style or inline job mapping '{jkv[0]}' is not allowed"
                    )
                    continue
                if jkv[0] in seen_job_ids:
                    errors.append(f"{label}:{lineno}: duplicate job id '{jkv[0]}'")
                seen_job_ids.add(jkv[0])
                current_job_indent = indent
                _flush_block_scalar()
                _finalize_job()
                current_job_id = jkv[0]
                continue

        if current_job_id is None or current_job_indent is None:
            continue

        if current_job_child_indent is None and indent > current_job_indent:
            current_job_child_indent = indent

        if in_job_permissions and indent <= job_perm_indent:
            in_job_permissions = False

        if in_job_permissions and indent > job_perm_indent:
            pkv = _split_yaml_kv(stripped)
            if pkv is None or _unquote_yaml_scalar(pkv[1]) not in {"read", "none", "write"}:
                errors.append(f"{label}:{lineno}: invalid job-level permission scope '{stripped}'")
            elif _unquote_yaml_scalar(pkv[1]) == "write":
                errors.append(f"{label}:{lineno}: job-level permission must be least-privilege (no 'write': '{stripped}')")
            continue

        if in_steps and indent <= steps_key_indent:
            _finalize_step()
            in_steps = False
            step_item_indent = None

        if current_job_child_indent is not None and indent == current_job_child_indent and not in_steps:
            ckv = _split_yaml_kv(stripped)
            if ckv is not None:
                ck, cv = ckv
                if ck == "name":
                    job_name = _unquote_yaml_scalar(cv)
                    if job_name:
                        current_job_display_name = job_name
                elif ck == "permissions":
                    rhs_p = _unquote_yaml_scalar(cv)
                    if not rhs_p:
                        in_job_permissions = True
                        job_perm_indent = indent
                    elif rhs_p == "write-all":
                        errors.append(f"{label}:{lineno}: job '{current_job_id}' forbidden `permissions: write-all`")
                    elif rhs_p.startswith("{") and rhs_p.endswith("}"):
                        _validate_flow_permissions(rhs_p, label, lineno, "job-level", errors)
                    elif rhs_p not in {"read-all", "{}"}:
                        errors.append(f"{label}:{lineno}: job '{current_job_id}' unsupported permissions value '{rhs_p}'")
                elif ck == "timeout-minutes":
                    val_str = _unquote_yaml_scalar(cv)
                    if val_str.isascii() and val_str.isdigit() and int(val_str) > 0:
                        current_job_has_timeout = True
                    else:
                        errors.append(
                            f"{label}:{lineno}: job '{current_job_id}' timeout-minutes must be a positive integer"
                        )
                elif ck == "steps":
                    current_job_has_steps = True
                    if cv:
                        _validate_flow_steps_seq(cv, comment, label, lineno, errors)
                    else:
                        in_steps = True
                        steps_key_indent = indent
            if _is_block_scalar_header(stripped):
                block_scalar_parent_indent = indent
            continue

        if not in_steps:
            if _is_block_scalar_header(stripped):
                block_scalar_parent_indent = indent
            continue

        if stripped.startswith("- ") or stripped == "-":
            if step_item_indent is None or indent == step_item_indent:
                _finalize_step()
                step_item_indent = indent
                item_body = stripped[1:].strip()
                if not item_body:
                    continue
                if item_body.startswith("{"):
                    _validate_flow_step_obj(item_body, comment, label, lineno, errors)
                    continue
                key_indent = indent + (len(stripped) - len(item_body))
                line_body = item_body
            else:
                if _is_block_scalar_header(stripped):
                    block_scalar_parent_indent = indent
                continue
        else:
            key_indent = indent
            line_body = stripped

        if step_in_with and key_indent <= step_with_indent:
            step_in_with = False
            step_with_child_indent = None

        skv = _split_yaml_kv(line_body)

        if step_in_with and key_indent > step_with_indent:
            if step_with_child_indent is None:
                step_with_child_indent = key_indent
            if key_indent == step_with_child_indent and skv is not None:
                if skv[0] in step_with_seen_keys:
                    errors.append(f"{label}:{lineno}: duplicate 'with' key '{skv[0]}'")
                step_with_seen_keys.add(skv[0])
                if skv[0] == "persist-credentials":
                    step_persist_credentials_false = _unquote_yaml_scalar(skv[1]).lower() == "false"
                elif skv[0] == "script":
                    if _is_block_scalar_header(line_body):
                        block_scalar_parent_indent = key_indent
                        block_scalar_is_run = True
                        block_scalar_start_line = lineno
                        block_scalar_buf = []
                    else:
                        plain_run_indent = key_indent
                        plain_run_line = lineno
                        plain_run_buf = [_unquote_yaml_scalar(skv[1])]
                    continue
            if _is_block_scalar_header(line_body):
                block_scalar_parent_indent = key_indent
            continue

        if skv is not None:
            if skv[0] in step_seen_keys:
                errors.append(f"{label}:{lineno}: duplicate step key '{skv[0]}'")
            step_seen_keys.add(skv[0])

        if skv is not None and skv[0] == "uses":
            action_ref = _unquote_yaml_scalar(skv[1])
            act = _validate_action_ref(action_ref, comment, label, lineno, errors)
            if act == "actions/checkout" and step_checkout_line is None:
                step_checkout_line = lineno
            continue

        if skv is not None and skv[0] == "run":
            if _is_block_scalar_header(line_body):
                block_scalar_parent_indent = key_indent
                block_scalar_is_run = True
                block_scalar_start_line = lineno
                block_scalar_buf = []
            else:
                plain_run_indent = key_indent
                plain_run_line = lineno
                plain_run_buf = [_unquote_yaml_scalar(skv[1])]
            continue

        if skv is not None and skv[0] == "with":
            if not skv[1]:
                step_in_with = True
                step_with_indent = key_indent
                step_with_child_indent = None
            elif skv[1].startswith("{") and skv[1].endswith("}"):
                w_entries, w_bal = _split_flow_items(skv[1][1:-1])
                if not w_bal:
                    errors.append(f"{label}:{lineno}: unbalanced flow-style 'with:' mapping")
                else:
                    for we in w_entries:
                        wkv = _split_yaml_kv(we)
                        if wkv:
                            if wkv[0] in step_with_seen_keys:
                                errors.append(f"{label}:{lineno}: duplicate 'with' key '{wkv[0]}'")
                            step_with_seen_keys.add(wkv[0])
                            if wkv[0] == "persist-credentials":
                                step_persist_credentials_false = _unquote_yaml_scalar(wkv[1]).lower() == "false"
                            elif wkv[0] == "script":
                                _scan_run_expressions(_unquote_yaml_scalar(wkv[1]), label, lineno, errors)
            else:
                errors.append(f"{label}:{lineno}: unsupported or multiline flow-style 'with:' value '{skv[1]}'")
            continue

        if _is_block_scalar_header(line_body):
            block_scalar_parent_indent = key_indent

    _flush_block_scalar()
    _flush_plain_run()
    _finalize_job()

    if not has_top_permissions:
        errors.append(f"{label}: missing top-level `permissions:` declaration")
    elif not permissions_valid:
        errors.append(f"{label}: top-level `permissions:` must declare explicit least-privilege scopes")
    if not job_contexts:
        errors.append(f"{label}: no jobs discovered")

    return job_contexts, errors


def _workflow_has_pr_trigger(text: str) -> bool:
    """Return True if workflow triggers on pull_request."""
    in_on = False
    for raw_line in text.splitlines():
        code, _ = _split_yaml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent == 0:
            in_on = False
            kv = _split_yaml_kv(stripped)
            if kv is not None and kv[0] == "on":
                if not kv[1]:
                    in_on = True
                elif re.search(r"\bpull_request\b", kv[1]):
                    return True
        elif in_on and re.match(r"^(?:-\s*)?['\"]?pull_request['\"]?(?:\s*:|$)", stripped):
            return True
    return False


def check_workflows(root: Path) -> tuple[set[str], list[str]]:
    wf_dir = root / ".github" / "workflows"
    if _has_parent_symlink(wf_dir, root) or not wf_dir.is_dir():
        return set(), [".github/workflows: missing or symlink directory"]
    files = sorted(
        p for p in wf_dir.iterdir()
        if p.suffix.lower() in {".yml", ".yaml"} or p.is_symlink()
    )
    if not files:
        return set(), [".github/workflows: no workflow files found"]

    pr_contexts: set[str] = set()
    errors: list[str] = []
    for wf in files:
        label = f".github/workflows/{wf.name}"
        text, err = _read_contained_text(wf, root, label)
        if err or text is None:
            errors.append(err or f"{label}: unreadable")
            continue
        contexts, wf_errs = _parse_workflow(text, label)
        if _workflow_has_pr_trigger(text):
            pr_contexts |= contexts
        errors.extend(wf_errs)
    return pr_contexts, errors


def check_rulesets(root: Path, workflow_contexts: set[str], require_rulesets: bool = True) -> list[str]:
    rs_dir = root / ".github" / "rulesets"
    if not rs_dir.exists() and not rs_dir.is_symlink():
        return [".github/rulesets: missing rulesets directory"] if require_rulesets else []
    if _has_parent_symlink(rs_dir, root) or not rs_dir.is_dir():
        return [".github/rulesets: symlink or not a directory"]

    json_files = sorted(p for p in rs_dir.iterdir() if p.suffix.lower() == ".json" or p.is_symlink())
    if not json_files:
        return [".github/rulesets: no *.json ruleset definitions found"] if require_rulesets else []

    errors: list[str] = []
    for rs_path in json_files:
        label = f".github/rulesets/{rs_path.name}"
        text, err = _read_contained_text(rs_path, root, label)
        if err or text is None:
            errors.append(err or f"{label}: unreadable")
            continue
        _scan_leaks(text, label, errors)
        try:
            data: Any = _load_json_no_dup_keys(text)
        except ValueError as exc:
            errors.append(f"{label}: invalid JSON ({exc})")
            continue
        if not isinstance(data, dict):
            errors.append(f"{label}: root must be a JSON object")
            continue

        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{label}: 'name' must be a non-empty string")
        target = data.get("target")
        if target != "branch":
            errors.append(f"{label}: 'target' must be 'branch', got {target!r}")
        enforcement = data.get("enforcement")
        if enforcement != "active":
            errors.append(f"{label}: 'enforcement' must be 'active', got {enforcement!r}")
        bypass = data.get("bypass_actors")
        if bypass not in (None, []):
            errors.append(f"{label}: 'bypass_actors' must be absent or empty, got {bypass!r}")

        conditions = data.get("conditions")
        ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
        if not isinstance(ref_name, dict):
            errors.append(f"{label}: 'conditions.ref_name' must be an object")
        else:
            inc = ref_name.get("include")
            exc = ref_name.get("exclude")
            if not isinstance(inc, list) or not inc or not all(isinstance(x, str) and x.strip() for x in inc):
                errors.append(f"{label}: 'conditions.ref_name.include' must be a non-empty list of strings")
            elif not ({"refs/heads/main", "~DEFAULT_BRANCH"} & set(inc)):
                errors.append(
                    f"{label}: 'conditions.ref_name.include' must protect default branch ('refs/heads/main' or '~DEFAULT_BRANCH')"
                )
            if not isinstance(exc, list) or not all(isinstance(x, str) for x in exc):
                errors.append(f"{label}: 'conditions.ref_name.exclude' must be a list of strings")
            elif any(pat in FORBIDDEN_MAIN_EXCLUDES or fnmatch.fnmatchcase("refs/heads/main", pat) for pat in exc):
                errors.append(f"{label}: 'conditions.ref_name.exclude' must not exempt default branch ({exc!r})")

        rules = data.get("rules")
        if not isinstance(rules, list) or not rules:
            errors.append(f"{label}: 'rules' must be a non-empty list")
            continue

        seen_rule_types: set[str] = set()
        for idx, rule in enumerate(rules):
            if not isinstance(rule, dict):
                errors.append(f"{label}: rules[{idx}] must be an object")
                continue
            rtype = rule.get("type")
            if not isinstance(rtype, str) or rtype not in ALLOWED_RULE_TYPES:
                errors.append(f"{label}: rules[{idx}].type invalid ({rtype!r})")
                continue
            if rtype in seen_rule_types:
                errors.append(f"{label}: duplicate rule type '{rtype}'")
            seen_rule_types.add(rtype)
            if rtype == "pull_request":
                params = rule.get("parameters")
                if not isinstance(params, dict):
                    errors.append(f"{label}: rules[{idx}].parameters must be an object")
                else:
                    if params.get("allowed_merge_methods") != ["merge"]:
                        errors.append(
                            f"{label}: rules[{idx}].parameters.allowed_merge_methods must be ['merge'] (--merge only), got {params.get('allowed_merge_methods')!r}"
                        )
                    if params.get("required_review_thread_resolution") is not True:
                        errors.append(
                            f"{label}: rules[{idx}].parameters.required_review_thread_resolution must be true"
                        )
            elif rtype == "required_status_checks":
                params = rule.get("parameters")
                if not isinstance(params, dict):
                    errors.append(f"{label}: rules[{idx}].parameters must be an object")
                    continue
                if not isinstance(params.get("strict_required_status_checks_policy"), bool):
                    errors.append(
                        f"{label}: rules[{idx}].parameters.strict_required_status_checks_policy must be a boolean"
                    )
                checks = params.get("required_status_checks")
                if not isinstance(checks, list) or not checks:
                    errors.append(
                        f"{label}: rules[{idx}].parameters.required_status_checks must be a non-empty list"
                    )
                    continue
                for cidx, chk in enumerate(checks):
                    if not isinstance(chk, dict):
                        errors.append(f"{label}: rules[{idx}].required_status_checks[{cidx}] must be an object")
                        continue
                    ctx = chk.get("context")
                    if not isinstance(ctx, str) or not ctx.strip():
                        errors.append(
                            f"{label}: rules[{idx}].required_status_checks[{cidx}].context must be a non-empty string"
                        )
                    elif (require_rulesets or workflow_contexts) and ctx not in workflow_contexts:
                        errors.append(
                            f"{label}: rules[{idx}].required_status_checks[{cidx}].context '{ctx}' not found in workflow jobs {sorted(workflow_contexts)}"
                        )
                    if "integration_id" in chk:
                        iid = chk["integration_id"]
                        if isinstance(iid, bool) or not isinstance(iid, int) or iid <= 0:
                            errors.append(
                                f"{label}: rules[{idx}].required_status_checks[{cidx}].integration_id must be a positive integer"
                            )

        for req_rtype in ("deletion", "non_fast_forward", "required_signatures", "pull_request", "required_status_checks"):
            if req_rtype not in seen_rule_types:
                errors.append(f"{label}: missing required AutomatestHQ parity rule '{req_rtype}'")
    return errors


def check_dependabot(root: Path) -> list[str]:
    """Validate .github/dependabot.yml monitors github-actions weekly."""
    dep_path = root / DEPENDABOT_PATH
    text, err = _read_contained_text(dep_path, root, DEPENDABOT_PATH)
    if err or text is None:
        return [err or f"{DEPENDABOT_PATH}: missing required file"]

    errors: list[str] = []
    _scan_leaks(text, DEPENDABOT_PATH, errors)

    version_val: str | None = None
    seen_updates = False
    in_updates = False
    item_indent: int | None = None
    updates: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    in_schedule = False
    sched_indent = -1
    sched_child_indent: int | None = None
    in_submap = False
    submap_indent = -1

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        lead = raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]
        if "\t" in lead:
            errors.append(f"{DEPENDABOT_PATH}:{lineno}: tab indentation is invalid in YAML")
            continue
        code, _ = _split_yaml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue
        if _has_unbalanced_yaml_quotes(stripped):
            errors.append(f"{DEPENDABOT_PATH}:{lineno}: unbalanced quotes in YAML line")
            continue
        indent = len(code) - len(code.lstrip(" "))

        if indent == 0:
            in_updates = False
            in_schedule = False
            sched_child_indent = None
            in_submap = False
            if cur is not None:
                updates.append(cur)
                cur = None
            kv = _split_yaml_kv(stripped)
            if kv is None:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: invalid top-level YAML syntax '{stripped}'")
                continue
            k, rhs = kv
            if k == "version":
                if version_val is not None:
                    errors.append(f"{DEPENDABOT_PATH}:{lineno}: duplicate top-level key 'version'")
                version_val = rhs.strip()
            elif k == "updates":
                if seen_updates:
                    errors.append(f"{DEPENDABOT_PATH}:{lineno}: duplicate top-level key 'updates'")
                seen_updates = True
                if rhs:
                    errors.append(f"{DEPENDABOT_PATH}:{lineno}: 'updates' must be a YAML block sequence")
                else:
                    in_updates = True
            else:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: unexpected top-level key '{k}'")
            continue

        if not in_updates:
            errors.append(f"{DEPENDABOT_PATH}:{lineno}: unexpected indented content outside 'updates'")
            continue

        if in_submap and indent > submap_indent:
            continue
        if in_submap and indent <= submap_indent:
            in_submap = False

        if stripped.startswith("- ") or stripped == "-":
            if item_indent is None:
                item_indent = indent
            elif indent != item_indent:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: inconsistent sequence indentation in 'updates'")
                continue
            if cur is not None:
                updates.append(cur)
            cur = {"schedule": {}, "_seen_keys": set(), "_seen_sched_keys": set()}
            in_schedule = False
            sched_child_indent = None
            in_submap = False
            body = stripped[1:].strip()
            if not body:
                continue
            key_indent = indent + (len(stripped) - len(body))
        else:
            if cur is None or (item_indent is not None and indent <= item_indent):
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: invalid indentation in 'updates' item")
                continue
            body = stripped
            key_indent = indent

        if in_schedule and key_indent <= sched_indent:
            in_schedule = False
            sched_child_indent = None

        kv = _split_yaml_kv(body)
        if kv is None:
            errors.append(f"{DEPENDABOT_PATH}:{lineno}: invalid mapping line '{body}'")
            continue
        k, rhs = kv[0], _unquote_yaml_scalar(kv[1])

        if in_schedule:
            if sched_child_indent is None:
                sched_child_indent = key_indent
            if key_indent != sched_child_indent:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: unexpected nested indentation inside 'schedule'")
                continue
            if not kv[1]:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: nested mapping '{k}' inside 'schedule' is invalid")
                in_submap = True
                submap_indent = key_indent
                continue
            if k in cur["_seen_sched_keys"]:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: duplicate schedule key '{k}'")
            cur["_seen_sched_keys"].add(k)
            cur["schedule"][k] = rhs
            continue

        if k in cur["_seen_keys"]:
            errors.append(f"{DEPENDABOT_PATH}:{lineno}: duplicate updates entry key '{k}'")
        cur["_seen_keys"].add(k)

        if k == "schedule":
            if kv[1]:
                errors.append(f"{DEPENDABOT_PATH}:{lineno}: 'schedule' must be a YAML mapping")
            else:
                in_schedule = True
                sched_indent = key_indent
                sched_child_indent = None
        elif not kv[1]:
            in_submap = True
            submap_indent = key_indent
        else:
            if k == "open-pull-requests-limit":
                if not (rhs.isascii() and rhs.isdigit() and int(rhs) > 0):
                    errors.append(
                        f"{DEPENDABOT_PATH}:{lineno}: 'open-pull-requests-limit' must be a positive integer, got {rhs!r}"
                    )
            cur[k] = rhs

    if cur is not None:
        updates.append(cur)

    if version_val != "2":
        errors.append(f"{DEPENDABOT_PATH}: 'version' must be 2, got {version_val!r}")
    if not updates:
        errors.append(f"{DEPENDABOT_PATH}: 'updates' must declare at least one package ecosystem")
        return errors

    has_gh_actions_weekly = False
    for upd in updates:
        eco = upd.get("package-ecosystem")
        directory = upd.get("directory")
        interval = upd.get("schedule", {}).get("interval") if isinstance(upd.get("schedule"), dict) else None
        if eco == "github-actions" and directory == "/" and interval == "weekly":
            has_gh_actions_weekly = True
    if not has_gh_actions_weekly:
        errors.append(
            f"{DEPENDABOT_PATH}: must configure package-ecosystem 'github-actions' at directory '/' with schedule.interval 'weekly'"
        )
    return errors


def _has_unbalanced_yaml_quotes(code: str) -> bool:
    in_single = False
    in_double = False
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if in_single:
            if ch == "'":
                if i + 1 < n and code[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
                if i + 1 < n and code[i + 1] not in " \t,:]}#":
                    return True
        elif in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
                if i + 1 < n and code[i + 1] not in " \t,:]}#":
                    return True
        else:
            if ch == "'" and (i == 0 or code[i - 1].isspace() or code[i - 1] in ":[{,"):
                in_single = True
            elif ch == '"' and (i == 0 or code[i - 1].isspace() or code[i - 1] in ":[{,"):
                in_double = True
        i += 1
    return in_single or in_double


def _unquote_yaml_scalar(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == "'":
            return inner.replace("''", "'")
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return s


def _validate_https_url(url: str, label: str, errors: list[str]) -> bool:
    if not url or any(ch.isspace() for ch in url):
        errors.append(f"{label}: invalid or whitespace-containing URL {url!r}")
        return False
    try:
        sp = urlsplit(url)
    except ValueError as exc:
        errors.append(f"{label}: malformed URL {url!r} ({exc})")
        return False
    host = sp.hostname or ""
    host_labels = host.split(".")
    if (
        sp.scheme.lower() != "https"
        or not host
        or len(host_labels) < 2
        or any(not lbl for lbl in host_labels)
    ):
        errors.append(f"{label}: URL must use https:// with a valid host, got {url!r}")
        return False
    return True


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


def _strip_inline_code_spans(line: str) -> str:
    """CommonMark-accurate multi-backtick inline code span stripper."""
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            ticks = j - i
            close_idx = -1
            k = j
            while k < n:
                if line[k] == "`":
                    m = k
                    while m < n and line[m] == "`":
                        m += 1
                    if m - k == ticks:
                        close_idx = m
                        break
                    k = m
                else:
                    k += 1
            if close_idx != -1:
                i = close_idx
                continue
            out.append(line[i:j])
            i = j
        else:
            out.append(line[i])
            i += 1
    return "".join(out)


class _HtmlLinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.targets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        for k, v in attrs:
            kl = k.lower()
            if (t == "a" and kl == "href") or (t == "img" and kl == "src"):
                self.targets.append((v or "").strip())

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _scan_legacy_brand_names(text: str, label: str, errors: list[str]) -> None:
    prose = RAW_URL_RE.sub("", html.unescape(text))
    for bad in FORBIDDEN_LEGACY_BRAND_NAMES:
        if bad.casefold() == "automa-test":
            if "automa-test" in prose.casefold():
                errors.append(f"{label}: contains forbidden legacy string 'AUTOMA-TEST'")
        elif bad in prose:
            errors.append(f"{label}: contains legacy PascalCase product name {bad!r} (use Space-Separated Title Case)")


def _check_link_target(
    raw_target: str,
    doc_path: Path,
    root: Path,
    label: str,
    errors: list[str],
    extracted_targets: set[str],
) -> None:
    raw_target = raw_target.strip()
    if not raw_target:
        errors.append(f"{label}: empty Markdown/HTML link target")
        return
    if raw_target.startswith("<"):
        end_angle = raw_target.find(">")
        if end_angle == -1:
            errors.append(f"{label}: unclosed '<...>' Markdown link target {raw_target!r}")
            return
        target = raw_target[1:end_angle].strip()
    else:
        m_titled = re.match(r'^(\S+)\s+(?:"[^"]*"|\'[^\']*\')$', raw_target)
        if m_titled:
            target = m_titled.group(1)
        elif any(ch.isspace() for ch in raw_target):
            errors.append(f"{label}: whitespace in link target {raw_target!r}")
            return
        else:
            target = raw_target

    if not target:
        errors.append(f"{label}: empty link target")
        return
    if DISALLOWED_LINK_SCHEME_RE.match(target):
        errors.append(f"{label}: disallowed link scheme in {target!r}")
        return
    low_t = target.lower()
    if low_t.startswith("https://"):
        if _validate_https_url(target, label, errors):
            extracted_targets.add(target)
    elif low_t.startswith("mailto:"):
        addr = target[7:].split("?", 1)[0]
        parts = addr.split("@")
        if (
            len(parts) != 2
            or not parts[0]
            or not parts[1]
            or "." not in parts[1]
            or any(not p for p in parts[1].split("."))
            or any(ch.isspace() for ch in addr)
        ):
            errors.append(f"{label}: invalid mailto link {target!r}")
        else:
            extracted_targets.add(target)
    elif target.startswith("#"):
        if len(target) == 1:
            errors.append(f"{label}: empty fragment link '#'")
        else:
            extracted_targets.add(target)
    else:
        rel_part = target.split("#", 1)[0].split("?", 1)[0]
        if not rel_part or "\\" in rel_part:
            errors.append(f"{label}: invalid relative link {target!r}")
            return
        cand = doc_path.parent / rel_part
        root_res = root.resolve()
        if _has_parent_symlink(cand, root) or not cand.resolve().is_relative_to(root_res) or not cand.is_file():
            errors.append(f"{label}: broken relative link {target!r}")
        else:
            extracted_targets.add(rel_part)


def _validate_markdown_doc(
    text: str,
    doc_path: Path,
    root: Path,
    label: str,
    *,
    forbid_closing_verb_numbers: bool = False,
) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    extracted_targets: set[str] = set()
    _scan_leaks(text, label, errors)
    if forbid_closing_verb_numbers and CLOSING_VERB_NUMERIC_ISSUE_RE.search(text):
        errors.append(f"{label}: must not place a closing verb adjacent to a numeric issue reference")

    cleaned_text, unclosed_comment = _strip_html_comments(text)
    if unclosed_comment:
        errors.append(f"{label}: unclosed HTML comment")

    fence_char = ""
    fence_len = 0
    prose_lines: list[str] = []

    for lineno, line in enumerate(cleaned_text.splitlines(), start=1):
        m_fence = re.match(r"^\s{0,3}(`{3,}|~{3,})(.*)$", line)
        if m_fence:
            marker = m_fence.group(1)
            trailing = m_fence.group(2).strip()
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not trailing:
                fence_char = ""
                fence_len = 0
                continue
        if fence_char:
            continue

        line_no_code = _strip_inline_code_spans(line)
        prose_lines.append(line_no_code)

        m_ref = MD_REF_DEF_RE.match(line_no_code)
        if m_ref:
            _check_link_target(m_ref.group(1), doc_path, root, f"{label}:{lineno}", errors, extracted_targets)

        # Extract Markdown images first and replace with placeholder so nested [![alt](img)](url) exposes outer link.
        work_line = line_no_code
        while True:
            found_img = False

            def _cap_img(match: re.Match[str]) -> str:
                nonlocal found_img
                found_img = True
                _check_link_target(match.group(1), doc_path, root, f"{label}:{lineno}", errors, extracted_targets)
                return "img"

            work_line = MD_IMG_RE.sub(_cap_img, work_line)
            if not found_img:
                break

        for lm in MD_LINK_RE.finditer(work_line):
            _check_link_target(lm.group(2), doc_path, root, f"{label}:{lineno}", errors, extracted_targets)

        for am in MD_AUTOLINK_RE.finditer(line_no_code):
            _check_link_target(am.group(1), doc_path, root, f"{label}:{lineno}", errors, extracted_targets)

    if fence_char:
        errors.append(f"{label}: unclosed Markdown fenced code block")

    full_prose = "\n".join(prose_lines)
    if "<" in full_prose:
        hp = _HtmlLinkExtractor()
        hp.feed(full_prose)
        hp.close()
        for ht in hp.targets:
            _check_link_target(ht, doc_path, root, label, errors, extracted_targets)

    _scan_legacy_brand_names(full_prose, label, errors)
    return errors, extracted_targets


def _validate_issue_config(text: str, label: str) -> list[str]:
    errors: list[str] = []
    _scan_leaks(text, label, errors)
    if CLOSING_VERB_NUMERIC_ISSUE_RE.search(text):
        errors.append(f"{label}: must not place a closing verb adjacent to a numeric issue reference")

    blank_issues_val: str | None = None
    seen_contact_links = False
    in_contact_links = False
    links: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    item_indent: int | None = None

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        lead = raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]
        if "\t" in lead:
            errors.append(f"{label}:{lineno}: tab indentation is invalid in YAML")
            continue
        code, _ = _split_yaml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue
        if _has_unbalanced_yaml_quotes(stripped):
            errors.append(f"{label}:{lineno}: unbalanced quotes in YAML line")
            continue
        indent = len(code) - len(code.lstrip(" "))

        if indent == 0:
            in_contact_links = False
            if current is not None:
                links.append(current)
                current = None
            kv = _split_yaml_kv(stripped)
            if kv is None:
                errors.append(f"{label}:{lineno}: invalid top-level YAML syntax '{stripped}'")
                continue
            key, rhs = kv
            if key == "blank_issues_enabled":
                if blank_issues_val is not None:
                    errors.append(f"{label}:{lineno}: duplicate key 'blank_issues_enabled'")
                blank_issues_val = rhs
            elif key == "contact_links":
                if seen_contact_links:
                    errors.append(f"{label}:{lineno}: duplicate key 'contact_links'")
                seen_contact_links = True
                if rhs:
                    errors.append(f"{label}:{lineno}: 'contact_links' must be a YAML block sequence")
                else:
                    in_contact_links = True
            else:
                errors.append(f"{label}:{lineno}: unexpected top-level key '{key}' in config.yml")
            continue

        if not in_contact_links:
            errors.append(f"{label}:{lineno}: unexpected indented content outside 'contact_links'")
            continue

        if stripped.startswith("- ") or stripped == "-":
            if item_indent is None:
                item_indent = indent
            elif indent != item_indent:
                errors.append(f"{label}:{lineno}: inconsistent sequence indentation in 'contact_links'")
                continue
            if current is not None:
                links.append(current)
            current = {}
            body = stripped[1:].strip()
            if not body:
                continue
        else:
            if current is None or (item_indent is not None and indent <= item_indent):
                errors.append(f"{label}:{lineno}: invalid indentation in 'contact_links' item")
                continue
            body = stripped

        ikv = _split_yaml_kv(body)
        if ikv is None:
            errors.append(f"{label}:{lineno}: invalid mapping entry '{body}' in 'contact_links'")
            continue
        ik, iv = ikv[0], _unquote_yaml_scalar(ikv[1])
        if ik not in {"name", "url", "about"}:
            errors.append(f"{label}:{lineno}: unexpected contact_links key '{ik}'")
            continue
        if ik in current:
            errors.append(f"{label}:{lineno}: duplicate contact_links key '{ik}'")
            continue
        current[ik] = iv

    if current is not None:
        links.append(current)

    if blank_issues_val != "false":
        errors.append(f"{label}: 'blank_issues_enabled' must be explicitly 'false', got {blank_issues_val!r}")
    if not links:
        errors.append(f"{label}: 'contact_links' must contain at least one redirect entry")
        return errors

    seen_urls: set[str] = set()
    seen_names: set[str] = set()
    for idx, entry in enumerate(links):
        for req_k in ("name", "url", "about"):
            if not entry.get(req_k, "").strip():
                errors.append(f"{label}: contact_links[{idx}] missing non-empty '{req_k}'")
        url = entry.get("url", "").strip()
        name = entry.get("name", "").strip()
        if url:
            if _validate_https_url(url, f"{label}: contact_links[{idx}].url", errors):
                if url in seen_urls:
                    errors.append(f"{label}: duplicate contact_links URL {url!r}")
                seen_urls.add(url)
        if name:
            if name in seen_names:
                errors.append(f"{label}: duplicate contact_links name {name!r}")
            seen_names.add(name)
        for text_val in (name, entry.get("about", "")):
            _scan_legacy_brand_names(text_val, f"{label}: contact_links[{idx}]", errors)

    for req_url in REQUIRED_ISSUE_CONFIG_URLS:
        if req_url not in seen_urls:
            errors.append(f"{label}: missing required canonical redirect contact_link URL {req_url!r}")
    return errors


def _validate_issue_form(text: str, form_path: Path, root: Path, label: str) -> list[str]:
    errors: list[str] = []
    _scan_leaks(text, label, errors)
    if CLOSING_VERB_NUMERIC_ISSUE_RE.search(text):
        errors.append(f"{label}: must not place a closing verb adjacent to a numeric issue reference")

    top_keys: dict[str, str] = {}
    in_body = False
    body_item_indent: int | None = None
    items: list[dict[str, Any]] = []
    cur_item: dict[str, Any] | None = None
    in_attributes = False
    attr_indent = -1
    in_options = False
    opt_indent = -1
    in_validations = False
    val_indent = -1
    cur_option_map: dict[str, str] | None = None
    cur_option_indent = -1

    block_scalar_parent_indent: int | None = None
    block_scalar_content_indent: int | None = None
    block_scalar_target: tuple[dict[str, Any], str] | None = None
    block_scalar_lines: list[str] = []

    def _flush_block_scalar() -> None:
        nonlocal block_scalar_parent_indent, block_scalar_content_indent, block_scalar_target, block_scalar_lines
        if block_scalar_target is not None:
            target_dict, target_key = block_scalar_target
            target_dict[target_key] = "\n".join(block_scalar_lines).strip()
        block_scalar_parent_indent = None
        block_scalar_content_indent = None
        block_scalar_target = None
        block_scalar_lines = []

    def _flush_option_map() -> None:
        nonlocal cur_option_map, cur_option_indent
        if cur_option_map is not None and cur_item is not None:
            cur_item["options"].append(cur_option_map)
        cur_option_map = None
        cur_option_indent = -1

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        lead = raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]
        if "\t" in lead:
            errors.append(f"{label}:{lineno}: tab indentation is invalid in YAML")
            continue

        stripped_raw = raw_line.strip()
        indent_raw = len(raw_line) - len(raw_line.lstrip(" "))

        if block_scalar_parent_indent is not None:
            if not stripped_raw or indent_raw > block_scalar_parent_indent:
                if block_scalar_target is not None:
                    if not stripped_raw:
                        block_scalar_lines.append("")
                    else:
                        if block_scalar_content_indent is None:
                            block_scalar_content_indent = indent_raw
                        dedent = min(indent_raw, block_scalar_content_indent)
                        block_scalar_lines.append(raw_line[dedent:])
                continue
            _flush_block_scalar()

        code, _ = _split_yaml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue
        if _has_unbalanced_yaml_quotes(stripped):
            errors.append(f"{label}:{lineno}: unbalanced quotes in YAML line")
            continue
        indent = len(code) - len(code.lstrip(" "))

        if indent == 0:
            _flush_option_map()
            in_body = False
            in_attributes = False
            in_options = False
            in_validations = False
            if cur_item is not None:
                items.append(cur_item)
                cur_item = None
            kv = _split_yaml_kv(stripped)
            if kv is None:
                errors.append(f"{label}:{lineno}: invalid top-level YAML syntax '{stripped}'")
                continue
            k, rhs = kv
            if k in top_keys:
                errors.append(f"{label}:{lineno}: duplicate top-level key '{k}'")
            top_keys[k] = _unquote_yaml_scalar(rhs)
            if k == "body":
                if rhs:
                    errors.append(f"{label}:{lineno}: 'body' must be a YAML block sequence")
                else:
                    in_body = True
            elif _is_block_scalar_header(stripped):
                block_scalar_parent_indent = indent
            continue

        if not in_body:
            if _is_block_scalar_header(stripped):
                block_scalar_parent_indent = indent
            continue

        if stripped.startswith("- ") or stripped == "-":
            if body_item_indent is None or indent == body_item_indent:
                _flush_option_map()
                body_item_indent = indent
                in_attributes = False
                in_options = False
                in_validations = False
                if cur_item is not None:
                    items.append(cur_item)
                cur_item = {"attributes": {}, "options": [], "validations": {}, "_seen_keys": set()}
                body_line = stripped[1:].strip()
                if not body_line:
                    continue
                key_indent = indent + (len(stripped) - len(body_line))
            elif in_options and indent > opt_indent:
                _flush_option_map()
                opt_raw = stripped[1:].strip()
                okv = _split_yaml_kv(opt_raw)
                if okv is not None:
                    cur_option_map = {okv[0]: _unquote_yaml_scalar(okv[1])}
                    cur_option_indent = indent
                else:
                    opt_val = _unquote_yaml_scalar(opt_raw)
                    if cur_item is not None and opt_val:
                        cur_item["options"].append(opt_val)
                continue
            else:
                errors.append(f"{label}:{lineno}: unexpected nested list item '{stripped}'")
                continue
        else:
            key_indent = indent
            body_line = stripped

        if cur_item is None:
            errors.append(f"{label}:{lineno}: unexpected YAML content before body item")
            continue

        if in_options and key_indent <= opt_indent:
            _flush_option_map()
            in_options = False
        if in_attributes and key_indent <= attr_indent:
            in_attributes = False
        if in_validations and key_indent <= val_indent:
            in_validations = False

        if cur_option_map is not None and key_indent > cur_option_indent:
            okv = _split_yaml_kv(body_line)
            if okv is None:
                errors.append(f"{label}:{lineno}: invalid option mapping line '{body_line}'")
                continue
            if okv[0] in cur_option_map:
                errors.append(f"{label}:{lineno}: duplicate option key '{okv[0]}'")
            cur_option_map[okv[0]] = _unquote_yaml_scalar(okv[1])
            continue

        kv = _split_yaml_kv(body_line)
        if kv is None:
            errors.append(f"{label}:{lineno}: invalid YAML mapping line '{body_line}'")
            continue
        k, rhs = kv

        if in_validations:
            if k in cur_item["validations"]:
                errors.append(f"{label}:{lineno}: duplicate validations key '{k}'")
            cur_item["validations"][k] = _unquote_yaml_scalar(rhs)
            continue

        if in_attributes:
            if k == "options":
                if "options" in cur_item["attributes"]:
                    errors.append(f"{label}:{lineno}: duplicate attributes key 'options'")
                cur_item["attributes"]["options"] = "sequence"
                if not rhs:
                    in_options = True
                    opt_indent = key_indent
                else:
                    errors.append(f"{label}:{lineno}: 'options' must be a YAML block sequence")
            elif _is_block_scalar_header(body_line):
                if k in cur_item["attributes"]:
                    errors.append(f"{label}:{lineno}: duplicate attributes key '{k}'")
                block_scalar_parent_indent = key_indent
                block_scalar_content_indent = None
                block_scalar_target = (cur_item["attributes"], k)
                block_scalar_lines = []
            else:
                if k in cur_item["attributes"]:
                    errors.append(f"{label}:{lineno}: duplicate attributes key '{k}'")
                cur_item["attributes"][k] = _unquote_yaml_scalar(rhs)
            continue

        if k in cur_item["_seen_keys"]:
            errors.append(f"{label}:{lineno}: duplicate body item key '{k}'")
        cur_item["_seen_keys"].add(k)

        if k == "attributes" and not rhs:
            in_attributes = True
            attr_indent = key_indent
            continue
        if k == "validations" and not rhs:
            in_validations = True
            val_indent = key_indent
            continue
        if _is_block_scalar_header(body_line):
            block_scalar_parent_indent = key_indent
            continue
        cur_item[k] = _unquote_yaml_scalar(rhs)

    _flush_block_scalar()
    _flush_option_map()
    if cur_item is not None:
        items.append(cur_item)

    if not top_keys.get("name", "").strip():
        errors.append(f"{label}: missing non-empty top-level 'name'")
    else:
        _scan_legacy_brand_names(top_keys["name"], f"{label}:name", errors)
    if not top_keys.get("description", "").strip():
        errors.append(f"{label}: missing non-empty top-level 'description'")
    else:
        _scan_legacy_brand_names(top_keys["description"], f"{label}:description", errors)
    if not items:
        errors.append(f"{label}: 'body' must contain at least one form field")
        return errors

    markdown_links: set[str] = set()
    for idx, item in enumerate(items):
        ftype = str(item.get("type", "")).strip()
        if ftype not in ALLOWED_ISSUE_FORM_TYPES:
            errors.append(f"{label}: body[{idx}].type invalid ({ftype!r})")
            continue
        attrs = item.get("attributes")
        if not isinstance(attrs, dict) or not attrs:
            errors.append(f"{label}: body[{idx}] missing 'attributes'")
            continue
        if ftype == "markdown":
            val = str(attrs.get("value", "")).strip()
            if not val:
                errors.append(f"{label}: body[{idx}] markdown field missing non-empty attributes.value")
            else:
                md_errs, md_targets = _validate_markdown_doc(
                    val,
                    form_path,
                    root,
                    f"{label}:body[{idx}].attributes.value",
                    forbid_closing_verb_numbers=True,
                )
                errors.extend(md_errs)
                markdown_links |= md_targets
        else:
            if not str(item.get("id", "")).strip():
                errors.append(f"{label}: body[{idx}] ({ftype}) missing non-empty 'id'")
            if not str(attrs.get("label", "")).strip():
                errors.append(f"{label}: body[{idx}] ({ftype}) missing non-empty attributes.label")
            for attr_k in ("label", "description", "placeholder"):
                if attr_k in attrs and isinstance(attrs[attr_k], str):
                    _scan_legacy_brand_names(attrs[attr_k], f"{label}:body[{idx}].attributes.{attr_k}", errors)
            opts = item.get("options", [])
            if ftype == "dropdown":
                if not opts or not all(isinstance(o, str) and o.strip() for o in opts):
                    errors.append(f"{label}: body[{idx}] (dropdown) missing non-empty string attributes.options")
                else:
                    for opt in opts:
                        _scan_legacy_brand_names(opt, f"{label}:body[{idx}].attributes.options", errors)
            elif ftype == "checkboxes":
                if not opts or not all(isinstance(o, dict) and str(o.get("label", "")).strip() for o in opts):
                    errors.append(f"{label}: body[{idx}] (checkboxes) options must be mappings with non-empty 'label'")
                else:
                    for opt in opts:
                        _scan_legacy_brand_names(str(opt["label"]), f"{label}:body[{idx}].attributes.options", errors)

    if form_path.name == "legacy_redirect.yml":
        for req_url in (
            "https://github.com/AutomatestHQ/shaft/issues",
            "https://github.com/ShaftHQ/shafthq.github.io/issues",
        ):
            if req_url not in markdown_links:
                errors.append(f"{label}: markdown banner must link canonical redirect target {req_url!r}")
    return errors


def check_issue_templates(root: Path) -> list[str]:
    tpl_dir = root / ISSUE_TEMPLATE_DIR
    if _has_parent_symlink(tpl_dir, root) or not tpl_dir.is_dir():
        return [f"{ISSUE_TEMPLATE_DIR}: missing or symlink directory"]

    errors: list[str] = []
    files = sorted(tpl_dir.iterdir())
    if not files:
        return [f"{ISSUE_TEMPLATE_DIR}: no issue template files found"]

    seen_config = False
    form_count = 0
    for entry in files:
        label = f"{ISSUE_TEMPLATE_DIR}/{entry.name}"
        if entry.is_symlink():
            errors.append(f"{label}: symlink is not allowed")
            continue
        if not entry.is_file() or entry.suffix.lower() not in {".yml", ".yaml"}:
            errors.append(f"{label}: unexpected non-YAML entry in {ISSUE_TEMPLATE_DIR}")
            continue
        text, err = _read_contained_text(entry, root, label)
        if err or text is None:
            errors.append(err or f"{label}: unreadable")
            continue
        if entry.name == "config.yml":
            seen_config = True
            errors.extend(_validate_issue_config(text, label))
        else:
            form_count += 1
            errors.extend(_validate_issue_form(text, entry, root, label))

    if not seen_config:
        errors.append(f"{ISSUE_TEMPLATE_DIR}/config.yml: missing required issue chooser config")
    if form_count == 0:
        errors.append(f"{ISSUE_TEMPLATE_DIR}: missing structured redirect/maintenance YAML issue form template")
    return errors


def check_community_health(root: Path, required_files: tuple[str, ...] = REQUIRED_COMMUNITY_HEALTH_FILES) -> list[str]:
    errors: list[str] = []
    for rel in required_files:
        doc_path = root / rel
        text, err = _read_contained_text(doc_path, root, rel)
        if err or text is None:
            errors.append(err or f"{rel}: unreadable")
            continue
        if len(text.strip()) < 40:
            errors.append(f"{rel}: content too short to be a valid community health default")
            continue
        md_errs, link_targets = _validate_markdown_doc(text, doc_path, root, rel)
        errors.extend(md_errs)

        if rel == "SECURITY.md":
            low = text.lower()
            if "do not open a public" not in low or "advisories" not in low:
                errors.append("SECURITY.md: must instruct reporters to use private advisories, not public issues")
            for target in (
                "https://github.com/AutomatestHQ/shaft/security/advisories/new",
                "https://github.com/AutomatestHQ/.github/blob/main/SECURITY.md",
            ):
                if target not in link_targets:
                    errors.append(f"SECURITY.md: missing exact canonical redirect link {target!r}")
        elif rel == "CODE_OF_CONDUCT.md":
            low = text.lower()
            if "our pledge" not in low or "enforcement" not in low:
                errors.append("CODE_OF_CONDUCT.md: must include Our Pledge and Enforcement sections")
            for target in (
                "https://github.com/ShaftHQ",
                "https://github.com/AutomatestHQ",
                "https://www.contributor-covenant.org/version/2/1/code_of_conduct.html",
            ):
                if target not in link_targets:
                    errors.append(f"CODE_OF_CONDUCT.md: missing exact canonical reference link {target!r}")
        elif rel == "SUPPORT.md":
            for target in (
                "https://docs.automatest.org/",
                "https://github.com/AutomatestHQ/shaft/issues",
                "https://github.com/ShaftHQ/shafthq.github.io/issues",
                "https://github.com/AutomatestHQ/.github/blob/main/SUPPORT.md",
                "SECURITY.md",
            ):
                if target not in link_targets:
                    errors.append(f"SUPPORT.md: missing exact canonical redirect link {target!r}")

    pr_tpl_path = root / PULL_REQUEST_TEMPLATE_PATH
    pr_text, pr_err = _read_contained_text(pr_tpl_path, root, PULL_REQUEST_TEMPLATE_PATH)
    if pr_err or pr_text is None:
        errors.append(pr_err or f"{PULL_REQUEST_TEMPLATE_PATH}: missing required PR template")
    else:
        pr_errs, _ = _validate_markdown_doc(
            pr_text,
            pr_tpl_path,
            root,
            PULL_REQUEST_TEMPLATE_PATH,
            forbid_closing_verb_numbers=True,
        )
        errors.extend(pr_errs)
        for req_marker in ("Caliber v2.1", "#0F172A", "#C4162A", "#526378", "closingIssuesReferences"):
            if req_marker not in pr_text:
                errors.append(f"{PULL_REQUEST_TEMPLATE_PATH}: missing required hygiene checklist marker {req_marker!r}")

    return errors


def check_repo(root: Path) -> list[str]:
    root = root.resolve()
    workflow_contexts, wf_errs = check_workflows(root)
    dep_errs = check_dependabot(root)
    rs_errs = check_rulesets(root, workflow_contexts, require_rulesets=True)
    ch_errs = check_community_health(root)
    tpl_errs = check_issue_templates(root)
    return wf_errs + dep_errs + rs_errs + ch_errs + tpl_errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = ap.parse_args()
    errors = check_repo(args.root)
    if errors:
        print(f"GOVERNANCE_FAIL ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        "GOVERNANCE_PASS: rulesets, pinned Node 24 actions, community health defaults, and redirect issue/PR templates verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
