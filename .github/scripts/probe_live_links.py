#!/usr/bin/env python3
"""SSRF-safe live HTTP redirect, hosted CDN SVG integrity, and profile README link probe."""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset({
    "github.com",
    "raw.githubusercontent.com",
    "shafthq.github.io",
    "docs.automatest.org",
    "automatesthq.github.io",
    "www.automatest.org",
})
BADGE_ONLY_IMG_HOSTS: frozenset[str] = frozenset({"img.shields.io"})

DEFAULT_REDIRECT_SOURCE = "https://shafthq.github.io/"
DEFAULT_REDIRECT_TARGET = "https://docs.automatest.org/"
RAW_ASSET_PREFIX = "https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/"

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
SVG_ROOT_TAG = "{http://www.w3.org/2000/svg}svg"
USER_AGENT = "ShaftHQ-Link-Probe/1.0 (+https://github.com/ShaftHQ/.github)"

_EXTRA_BLOCKED_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("100.64.0.0/10"),      # RFC 6598 CGNAT
    ipaddress.ip_network("198.18.0.0/15"),      # RFC 2544 benchmarking
    ipaddress.ip_network("64:ff9b::/96"),       # RFC 6052 well-known NAT64
    ipaddress.ip_network("64:ff9b:1::/48"),     # RFC 8215 local-use NAT64
)

_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_MD_REF_DEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)")
_MD_AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]*:[^>\s]+)>")
_SVG_DOCTYPE_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_DISALLOWED_SCHEME_RE = re.compile(r"^(?:javascript|vbscript|data|file|ftp):", re.IGNORECASE)


@dataclass(frozen=True)
class ProbeConfig:
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_HOSTS
    timeout: float = 10.0
    max_redirects: int = 5
    max_svg_bytes: int = 1_048_576
    max_link_preview_bytes: int = 4096
    retries: int = 1
    retry_delay: float = 0.5
    # Strictly programmatic flags for offline local-mock-server E2E tests (never CLI-exposed).
    allow_insecure_http_for_tests: bool = False
    allow_loopback_for_tests: bool = False


@dataclass(frozen=True)
class RedirectHop:
    status: int
    url: str
    location: str | None = None


@dataclass(frozen=True)
class FetchResult:
    initial_url: str
    final_url: str
    status: int
    content_type: str
    body: bytes
    truncated: bool
    hops: tuple[RedirectHop, ...] = field(default_factory=tuple)


class ProbeError(Exception):
    """Deterministic failure for SSRF, redirect, HTTP status, or asset integrity violations."""


def _has_parent_symlink(path: Path, root: Path) -> bool:
    cur = path
    root_res = root.resolve()
    while True:
        if cur.is_symlink():
            return True
        if cur == root or cur.resolve() == root_res or cur.parent == cur:
            return False
        cur = cur.parent


def _read_contained_text(path: Path, root: Path, label: str) -> str:
    root_res = root.resolve()
    if _has_parent_symlink(path, root):
        raise ProbeError(f"{label}: symlink is not allowed")
    if not path.is_file():
        raise ProbeError(f"{label}: missing required file")
    if not path.resolve().is_relative_to(root_res):
        raise ProbeError(f"{label}: path escapes repository root")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProbeError(f"{label}: unreadable UTF-8 ({exc})") from exc


def _load_json_no_dup_keys(text: str, label: str) -> Any:
    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"duplicate JSON key {k!r}")
            obj[k] = v
        return obj

    try:
        return json.loads(text, object_pairs_hook=_hook)
    except ValueError as exc:
        raise ProbeError(f"{label}: invalid JSON ({exc})") from exc


def strip_fragment(url: str) -> str:
    try:
        sp = urlsplit(url.strip())
    except ValueError as exc:
        raise ProbeError(f"SSRF_REJECT: malformed URL {url!r} ({exc})") from exc
    return urlunsplit((sp.scheme, sp.netloc, sp.path, sp.query, ""))


def validate_url(url: str, config: ProbeConfig) -> tuple[str, str, int, str]:
    """Validate URL against SSRF rules and return (scheme, host, port, request_target)."""
    if not url or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        raise ProbeError(f"SSRF_REJECT: URL contains whitespace or control characters: {url!r}")
    if "\\" in url:
        raise ProbeError(f"SSRF_REJECT: URL contains forbidden backslash: {url!r}")

    try:
        sp = urlsplit(url)
    except ValueError as exc:
        raise ProbeError(f"SSRF_REJECT: malformed URL {url!r} ({exc})") from exc

    scheme = sp.scheme.lower()
    if scheme == "https":
        default_port = 443
    elif scheme == "http" and config.allow_insecure_http_for_tests:
        default_port = 80
    else:
        raise ProbeError(f"SSRF_REJECT: disallowed scheme {scheme!r} in {url!r} (only https allowed)")

    if sp.username is not None or sp.password is not None or "@" in sp.netloc:
        raise ProbeError(f"SSRF_REJECT: userinfo is forbidden in URL {url!r}")

    host = (sp.hostname or "").rstrip(".").lower()
    if not host:
        raise ProbeError(f"SSRF_REJECT: missing hostname in URL {url!r}")

    try:
        port = sp.port if sp.port is not None else default_port
    except ValueError as exc:
        raise ProbeError(f"SSRF_REJECT: invalid port in URL {url!r} ({exc})") from exc

    if not config.allow_insecure_http_for_tests and port != 443:
        raise ProbeError(f"SSRF_REJECT: non-standard port {port} forbidden in live mode for {url!r}")
    if port < 1 or port > 65535:
        raise ProbeError(f"SSRF_REJECT: out-of-range port {port} in {url!r}")

    if host not in config.allowed_hosts:
        raise ProbeError(f"SSRF_REJECT: host {host!r} is not in allowlist for {url!r}")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not config.allow_loopback_for_tests:
            raise ProbeError(f"SSRF_REJECT: raw IP host {host!r} is forbidden in live mode")

    path = sp.path or "/"
    target = f"{path}?{sp.query}" if sp.query else path
    return scheme, host, port, target


def is_ip_allowed(ip_str: str, *, allow_loopback: bool = False) -> bool:
    """Return True iff ip_str is safe to connect to under SSRF IP policy."""
    raw = ip_str.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_ip_allowed(str(ip.ipv4_mapped), allow_loopback=allow_loopback)
        if ip.sixtofour is not None:
            return is_ip_allowed(str(ip.sixtofour), allow_loopback=allow_loopback)
        if ip.teredo is not None:
            return all(is_ip_allowed(str(addr), allow_loopback=allow_loopback) for addr in ip.teredo)

    if allow_loopback and ip.is_loopback:
        return True

    for blocked_net in _EXTRA_BLOCKED_NETWORKS:
        if ip.version == blocked_net.version and ip in blocked_net:
            return False

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return ip.is_global


def _resolve_and_validate_ips(host: str, port: int, config: ProbeConfig) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ProbeError(f"DNS_ERROR: failed to resolve {host!r}: {exc}") from exc

    ips: list[str] = []
    for info in infos:
        addr = info[4][0]
        if not is_ip_allowed(addr, allow_loopback=config.allow_loopback_for_tests):
            raise ProbeError(
                f"SSRF_REJECT: host {host!r} resolved to disallowed IP {addr!r}"
            )
        if addr not in ips:
            ips.append(addr)

    if not ips:
        raise ProbeError(f"DNS_ERROR: no stream addresses returned for {host!r}")
    return ips


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, pinned_ip: str, logical_host: str, port: int, timeout: float) -> None:
        super().__init__(logical_host, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip
        self._logical_host = logical_host

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self,
        pinned_ip: str,
        logical_host: str,
        port: int,
        timeout: float,
        context: ssl.SSLContext,
    ) -> None:
        super().__init__(logical_host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._logical_host = logical_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._logical_host)
        except Exception:
            raw_sock.close()
            raise


def _read_bounded_with_deadline(
    resp: http.client.HTTPResponse,
    conn: http.client.HTTPConnection,
    max_read_bytes: int,
    deadline: float,
) -> tuple[bytes, bool]:
    if max_read_bytes <= 0:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    limit = max_read_bytes + 1
    while total < limit:
        remaining_time = deadline - time.monotonic()
        if remaining_time <= 0:
            raise TimeoutError("total response read deadline exceeded")
        if conn.sock is not None:
            conn.sock.settimeout(remaining_time)
        chunk = resp.read(min(8192, limit - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    raw = b"".join(chunks)
    return raw[:max_read_bytes], len(raw) > max_read_bytes


def _single_request(
    scheme: str,
    host: str,
    port: int,
    target: str,
    config: ProbeConfig,
    max_read_bytes: int,
) -> tuple[int, str, str | None, bytes, bool]:
    timeout = max(0.2, min(30.0, float(config.timeout)))
    ips = _resolve_and_validate_ips(host, port, config)
    last_os_err: Exception | None = None
    last_transient_resp: tuple[int, str, str | None, bytes, bool] | None = None

    for attempt in range(max(0, config.retries) + 1):
        for ip in ips:
            conn: http.client.HTTPConnection | None = None
            try:
                deadline = time.monotonic() + timeout
                if scheme == "https":
                    ctx = ssl.create_default_context()
                    conn = _PinnedHTTPSConnection(ip, host, port, timeout=timeout, context=ctx)
                else:
                    conn = _PinnedHTTPConnection(ip, host, port, timeout=timeout)

                host_header = (
                    host
                    if (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
                    else f"{host}:{port}"
                )
                conn.request(
                    "GET",
                    target,
                    headers={
                        "Host": host_header,
                        "User-Agent": USER_AGENT,
                        "Accept-Encoding": "identity",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                status = resp.status
                content_type = resp.getheader("Content-Type") or ""
                location = resp.getheader("Location")
                effective_limit = 0 if status in REDIRECT_STATUSES else max_read_bytes
                body, truncated = _read_bounded_with_deadline(resp, conn, effective_limit, deadline)
                if status in (502, 503, 504):
                    last_transient_resp = (status, content_type, location, body, truncated)
                    continue
                return status, content_type, location, body, truncated
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                last_os_err = exc
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass
        if attempt < config.retries:
            time.sleep(config.retry_delay)

    if last_transient_resp is not None:
        return last_transient_resp
    raise ProbeError(f"HTTP_ERROR: request to {scheme}://{host}:{port}{target} failed: {last_os_err}")


def fetch_url(url: str, config: ProbeConfig, *, max_read_bytes: int | None = None) -> FetchResult:
    """Fetch URL with strict SSRF allowlisting, pinned-IP connections, and manual redirect validation."""
    read_limit = config.max_link_preview_bytes if max_read_bytes is None else max_read_bytes
    initial = strip_fragment(url)
    current = initial
    seen: set[str] = set()
    hops: list[RedirectHop] = []
    max_hops = max(0, min(10, config.max_redirects))

    for _ in range(max_hops + 1):
        scheme, host, port, target = validate_url(current, config)
        if current in seen:
            raise ProbeError(f"REDIRECT_LOOP: detected cycle revisiting {current!r}")
        seen.add(current)

        status, content_type, location, body, truncated = _single_request(
            scheme, host, port, target, config, max_read_bytes=read_limit
        )
        hops.append(RedirectHop(status=status, url=current, location=location))

        if status in REDIRECT_STATUSES:
            if not location or not location.strip():
                raise ProbeError(f"REDIRECT_ERROR: HTTP {status} from {current!r} missing Location header")
            if len(hops) > max_hops:
                raise ProbeError(f"REDIRECT_LIMIT: exceeded {max_hops} redirects starting from {initial!r}")
            try:
                joined = urljoin(current, location.strip())
            except ValueError as exc:
                raise ProbeError(f"REDIRECT_ERROR: invalid Location {location!r} ({exc})") from exc
            current = strip_fragment(joined)
            continue

        return FetchResult(
            initial_url=initial,
            final_url=current,
            status=status,
            content_type=content_type,
            body=body,
            truncated=truncated,
            hops=tuple(hops),
        )

    raise ProbeError(f"REDIRECT_LIMIT: exceeded {max_hops} redirects starting from {initial!r}")


class _HrefExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []
        self.img_srcs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        for k, v in attrs:
            kl = k.lower()
            val = (v or "").strip()
            if not val:
                continue
            if t == "a" and kl == "href":
                self.hrefs.append(val)
            elif t == "img" and kl == "src":
                self.img_srcs.append(val)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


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


def _extract_markdown_target(raw_target: str) -> str:
    s = raw_target.strip()
    if s.startswith("<") and ">" in s:
        return s[1 : s.find(">")].strip()
    m = re.match(r'^(\S+)\s+(?:"[^"]*"|\'[^\']*\')$', s)
    return m.group(1) if m else s


def _classify_external_url(raw: str, *, is_image: bool) -> tuple[str | None, str | None]:
    """Return (normalized_url_or_None, error_or_None) for a README link or image target."""
    s = raw.strip()
    if not s or s.startswith("#"):
        return None, None
    low = s.lower()
    if low.startswith("mailto:"):
        return None, None
    if _DISALLOWED_SCHEME_RE.match(s) or s.startswith("//"):
        return None, f"SSRF_REJECT: disallowed link/image URL {s!r}"
    if not low.startswith(("http://", "https://")):
        return None, None
    try:
        clean = strip_fragment(s)
        sp = urlsplit(clean)
    except (ProbeError, ValueError) as exc:
        return None, f"SSRF_REJECT: malformed URL {s!r} ({exc})"
    host = (sp.hostname or "").rstrip(".").lower()
    if is_image and host in BADGE_ONLY_IMG_HOSTS:
        validate_url(clean, ProbeConfig(allowed_hosts=BADGE_ONLY_IMG_HOSTS))
        return None, None
    return clean, None


def extract_probe_targets(root: Path) -> tuple[tuple[str, str, int], list[str], list[str]]:
    """Return ((redirect_src, redirect_dst, expected_status), svg_urls, readme_link_urls)."""
    root = root.resolve()
    readme_text = _read_contained_text(root / "profile" / "README.md", root, "profile/README.md")

    redirect_src = DEFAULT_REDIRECT_SOURCE
    redirect_dst = DEFAULT_REDIRECT_TARGET
    expected_redirect_status = 301

    catalog_path = root / "profile" / "catalog.json"
    if catalog_path.exists() or catalog_path.is_symlink():
        catalog_text = _read_contained_text(catalog_path, root, "profile/catalog.json")
        catalog = _load_json_no_dup_keys(catalog_text, "profile/catalog.json")
        if isinstance(catalog, dict) and isinstance(catalog.get("redirects"), dict):
            red = catalog["redirects"]
            if isinstance(red.get("docsLegacyOrigin"), str) and red["docsLegacyOrigin"].strip():
                redirect_src = red["docsLegacyOrigin"].strip()
            if isinstance(red.get("docsCanonicalOrigin"), str) and red["docsCanonicalOrigin"].strip():
                redirect_dst = red["docsCanonicalOrigin"].strip()
            if isinstance(red.get("expectedHttpStatus"), int) and not isinstance(red.get("expectedHttpStatus"), bool):
                expected_redirect_status = red["expectedHttpStatus"]

    cleaned, unclosed = _strip_html_comments(readme_text)
    if unclosed:
        raise ProbeError("profile/README.md: unclosed HTML comment")

    in_fence = False
    fence_char = ""
    fence_len = 0
    raw_links: list[str] = []
    raw_img_srcs: list[str] = []
    prose_lines: list[str] = []

    for line in cleaned.splitlines():
        mf = re.match(r"^\s{0,3}(`{3,}|~{3,})(.*)$", line)
        if mf:
            marker = mf.group(1)
            trailing = mf.group(2).strip()
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not trailing:
                in_fence = False
                continue
        if in_fence:
            continue

        line_no_code = _strip_inline_code_spans(line)
        prose_lines.append(line_no_code)

        mref = _MD_REF_DEF_RE.match(line_no_code)
        if mref:
            raw_links.append(_extract_markdown_target(mref.group(1)))
        # Extract Markdown images first and replace with placeholder so nested [![alt](img)](url) exposes outer link.
        work = line_no_code
        while True:
            found_img = False

            def _cap_img(match: re.Match[str]) -> str:
                nonlocal found_img
                found_img = True
                raw_img_srcs.append(_extract_markdown_target(match.group(1)))
                return "img"

            work = _MD_IMG_RE.sub(_cap_img, work)
            if not found_img:
                break
        for lm in _MD_LINK_RE.finditer(work):
            raw_links.append(_extract_markdown_target(lm.group(1)))
        for am in _MD_AUTOLINK_RE.finditer(line_no_code):
            raw_links.append(am.group(1).strip())

    if in_fence:
        raise ProbeError("profile/README.md: unclosed Markdown fenced code block")

    full_prose = "\n".join(prose_lines)
    if "<" in full_prose:
        hp = _HrefExtractor()
        hp.feed(full_prose)
        hp.close()
        raw_links.extend(hp.hrefs)
        raw_img_srcs.extend(hp.img_srcs)

    svg_urls_set: set[str] = set()
    assets_dir = root / "profile" / "assets"
    if _has_parent_symlink(assets_dir, root) or not assets_dir.is_dir():
        raise ProbeError("profile/assets: missing or symlink directory")
    for p in sorted(assets_dir.iterdir()):
        if p.is_symlink():
            raise ProbeError(f"profile/assets/{p.name}: symlink is not allowed")
        if p.is_file() and p.suffix.lower() == ".svg":
            svg_urls_set.add(f"{RAW_ASSET_PREFIX}{p.name}")

    link_urls: list[str] = []
    seen_links: set[str] = set()

    for src in raw_img_srcs:
        clean_src, err = _classify_external_url(src, is_image=True)
        if err:
            raise ProbeError(err)
        if clean_src is None:
            continue
        if clean_src.startswith(RAW_ASSET_PREFIX) and urlsplit(clean_src).path.lower().endswith(".svg"):
            svg_urls_set.add(clean_src)
        elif clean_src not in seen_links:
            seen_links.add(clean_src)
            link_urls.append(clean_src)

    for candidate in raw_links:
        clean, err = _classify_external_url(candidate, is_image=False)
        if err:
            raise ProbeError(err)
        if clean is not None and clean not in seen_links:
            seen_links.add(clean)
            link_urls.append(clean)

    return (redirect_src, redirect_dst, expected_redirect_status), sorted(svg_urls_set), link_urls


def verify_svg_response(url: str, res: FetchResult) -> list[str]:
    errors: list[str] = []
    if res.status != 200:
        errors.append(f"SVG_STATUS: {url} returned HTTP {res.status} (expected 200)")
        return errors
    media_type = res.content_type.split(";", 1)[0].strip().lower()
    if media_type != "image/svg+xml":
        errors.append(
            f"SVG_CONTENT_TYPE: {url} returned Content-Type {res.content_type!r} (expected 'image/svg+xml')"
        )
    if res.truncated:
        errors.append(f"SVG_SIZE: {url} exceeded maximum allowed SVG response size")
    if not res.body.strip():
        errors.append(f"SVG_EMPTY: {url} returned empty SVG body")
        return errors
    try:
        text = res.body.decode("utf-8").lstrip("\ufeff")
    except UnicodeDecodeError as exc:
        errors.append(f"SVG_UTF8: {url} returned invalid UTF-8 ({exc})")
        return errors
    if _SVG_DOCTYPE_RE.search(text):
        errors.append(f"SVG_UNSAFE_XML: {url} contains forbidden DOCTYPE/ENTITY declaration")
        return errors
    try:
        elem = ET.fromstring(text)
    except ET.ParseError as exc:
        errors.append(f"SVG_XML: {url} returned malformed SVG XML ({exc})")
        return errors
    if elem.tag != SVG_ROOT_TAG:
        errors.append(f"SVG_ROOT: {url} root element is {elem.tag!r} (expected {SVG_ROOT_TAG!r})")
    return errors


def verify_redirect_probe(
    source_url: str,
    expected_target_url: str,
    expected_first_status: int,
    config: ProbeConfig,
) -> list[str]:
    try:
        res = fetch_url(source_url, config, max_read_bytes=config.max_link_preview_bytes)
    except ProbeError as exc:
        return [f"REDIRECT_PROBE: {source_url} failed: {exc}"]

    errors: list[str] = []
    if len(res.hops) < 2:
        errors.append(
            f"REDIRECT_PROBE: {source_url} did not redirect (hops={len(res.hops)}, status={res.status})"
        )
    elif res.hops[0].status != expected_first_status:
        errors.append(
            f"REDIRECT_PROBE: {source_url} first hop returned HTTP {res.hops[0].status} (expected {expected_first_status})"
        )
    if res.final_url != strip_fragment(expected_target_url):
        errors.append(
            f"REDIRECT_PROBE: {source_url} resolved to {res.final_url!r} (expected {expected_target_url!r})"
        )
    if res.status != 200:
        errors.append(
            f"REDIRECT_PROBE: {source_url} final target {res.final_url!r} returned HTTP {res.status} (expected 200)"
        )
    return errors


def check_offline_contract(root: Path, config: ProbeConfig = ProbeConfig()) -> list[str]:
    """Validate URL extraction and strict SSRF allowlisting offline without network calls."""
    errors: list[str] = []
    try:
        (red_src, red_dst, red_status), svg_urls, link_urls = extract_probe_targets(root)
    except ProbeError as exc:
        return [str(exc)]

    if red_status not in REDIRECT_STATUSES:
        errors.append(f"REDIRECT_CONFIG: expected redirect status {red_status} is not an HTTP 3xx redirect")
    for label, url in [("redirect_source", red_src), ("redirect_target", red_dst)]:
        try:
            validate_url(url, config)
        except ProbeError as exc:
            errors.append(f"{label}: {exc}")

    if not svg_urls:
        errors.append("SVG_DISCOVERY: no hosted profile/assets/*.svg URLs discovered")
    for url in svg_urls:
        try:
            validate_url(url, config)
        except ProbeError as exc:
            errors.append(f"svg_url: {exc}")

    if not link_urls:
        errors.append("LINK_DISCOVERY: no HTTP/HTTPS links discovered in profile/README.md")
    for url in link_urls:
        try:
            validate_url(url, config)
        except ProbeError as exc:
            errors.append(f"readme_link: {exc}")

    return errors


def run_live_probe(
    root: Path,
    config: ProbeConfig = ProbeConfig(),
    *,
    redirect_override: tuple[str, str, int] | None = None,
    svg_urls_override: list[str] | None = None,
    link_urls_override: list[str] | None = None,
) -> tuple[list[str], dict[str, int]]:
    """Run all 3 live HTTP probes and return (errors, summary_counts)."""
    errors: list[str] = []
    try:
        extracted_redirect, extracted_svgs, extracted_links = extract_probe_targets(root)
    except ProbeError as exc:
        return [str(exc)], {"redirects": 0, "svgs": 0, "links": 0}

    red_src, red_dst, red_status = redirect_override or extracted_redirect
    svg_urls = extracted_svgs if svg_urls_override is None else svg_urls_override
    link_urls = extracted_links if link_urls_override is None else link_urls_override

    errors.extend(verify_redirect_probe(red_src, red_dst, red_status, config))

    for svg_url in svg_urls:
        try:
            res = fetch_url(svg_url, config, max_read_bytes=config.max_svg_bytes)
        except ProbeError as exc:
            errors.append(f"SVG_PROBE: {svg_url} failed: {exc}")
            continue
        errors.extend(verify_svg_response(svg_url, res))

    for link_url in link_urls:
        try:
            res = fetch_url(link_url, config, max_read_bytes=config.max_link_preview_bytes)
        except ProbeError as exc:
            errors.append(f"LINK_PROBE: {link_url} failed: {exc}")
            continue
        if res.status != 200:
            errors.append(
                f"LINK_STATUS: {link_url} resolved to {res.final_url!r} with HTTP {res.status} (expected 200)"
            )

    summary = {"redirects": 1, "svgs": len(svg_urls), "links": len(link_urls)}
    return errors, summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--timeout", type=float, default=10.0)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--offline-check",
        action="store_true",
        help="Validate allowlist and URL extraction without making outbound network requests.",
    )
    mode.add_argument(
        "--live",
        action="store_true",
        help="Execute live SSRF-allowlisted HTTP redirect, SVG CDN, and profile link probes.",
    )
    args = ap.parse_args()

    if args.timeout <= 0 or args.timeout > 30:
        print("PROBE_FAIL: --timeout must be in (0, 30] seconds", file=sys.stderr)
        return 1

    config = ProbeConfig(timeout=args.timeout)
    if args.offline_check:
        errors = check_offline_contract(args.root, config)
        if errors:
            print(f"PROBE_OFFLINE_FAIL ({len(errors)}):", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print("PROBE_OFFLINE_PASS: redirect config, hosted SVG URLs, and profile README links allowlisted.")
        return 0

    errors, summary = run_live_probe(args.root, config)
    if errors:
        print(f"PROBE_LIVE_FAIL ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        f"PROBE_LIVE_PASS: verified {summary['redirects']} redirect, "
        f"{summary['svgs']} hosted SVGs, and {summary['links']} profile links with 0 errors."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
