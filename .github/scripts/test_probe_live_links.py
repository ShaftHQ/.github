#!/usr/bin/env python3
"""Offline mock-server E2E and SSRF security tests for .github/scripts/probe_live_links.py (#20)."""
from __future__ import annotations

import contextlib
import http.server
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent / "probe_live_links.py"
REPO_ROOT = SCRIPT_PATH.parents[2]

spec = importlib.util.spec_from_file_location("probe_live_links", SCRIPT_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules["probe_live_links"] = mod
spec.loader.exec_module(mod)

VALID_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 20">'
    b'<rect width="100" height="20" fill="#0F172A"/></svg>'
)


class _MockFixtureHandler(http.server.BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes, float]] = {}
    stop_event: threading.Event = threading.Event()

    def do_GET(self) -> None:
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"not found")
            return
        status, headers, body, delay = entry
        if delay > 0:
            self.stop_event.wait(timeout=delay)
            if self.stop_event.is_set():
                return
        self.send_response(status)
        for hk, hv in headers.items():
            self.send_header(hk, hv)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                self.close_connection = True

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class LiveLinkProbeTests(unittest.TestCase):
    @contextlib.contextmanager
    def _mock_server(self, routes: dict[str, tuple[int, dict[str, str], bytes, float]]):
        stop_ev = threading.Event()

        class Handler(_MockFixtureHandler):
            pass

        Handler.routes = routes
        Handler.stop_event = stop_ev
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}", port
        finally:
            stop_ev.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    @contextlib.contextmanager
    def _temp_repo(self):
        td = Path(tempfile.mkdtemp(prefix="shafthq-probe-test-"))
        try:
            root = td / "repo"
            shutil.copytree(REPO_ROOT / "profile", root / "profile")
            yield root
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def _test_config(self, *, timeout: float = 2.0, max_redirects: int = 5) -> mod.ProbeConfig:
        return mod.ProbeConfig(
            allowed_hosts=frozenset({"127.0.0.1", "localhost"}),
            timeout=timeout,
            max_redirects=max_redirects,
            retries=0,
            retry_delay=0.0,
            allow_insecure_http_for_tests=True,
            allow_loopback_for_tests=True,
        )

    def test_offline_contract_passes_on_live_repo(self) -> None:
        self.assertEqual(mod.check_offline_contract(REPO_ROOT), [])
        (red_src, red_dst, red_status), svgs, links = mod.extract_probe_targets(REPO_ROOT)
        self.assertEqual(red_src, "https://shafthq.github.io/")
        self.assertEqual(red_dst, "https://docs.automatest.org/")
        self.assertEqual(red_status, 301)
        self.assertEqual(len(svgs), 4)
        self.assertIn("https://github.com/AutomatestHQ/shaft", links)
        self.assertIn("https://automatesthq.github.io/shaft/", links)
        self.assertIn("https://docs.automatest.org/shaft/", links)

    def test_e2e_mock_server_happy_path_redirect_svg_and_links(self) -> None:
        routes = {
            "/legacy/": (301, {"Location": "/docs/"}, b"", 0.0),
            "/docs/": (200, {"Content-Type": "text/html; charset=utf-8"}, b"<html>docs</html>", 0.0),
            "/assets/shaft-lockup-light.svg": (200, {"Content-Type": "image/svg+xml; charset=utf-8"}, VALID_SVG, 0.0),
            "/assets/shaft-lockup-dark.svg": (200, {"Content-Type": "image/svg+xml"}, VALID_SVG, 0.0),
            "/repo/shaft": (200, {"Content-Type": "text/html"}, b"<html>shaft</html>", 0.0),
            "/repo/old": (302, {"Location": "/repo/shaft"}, b"", 0.0),
        }
        with self._mock_server(routes) as (base, _):
            cfg = self._test_config()
            errs, summary = mod.run_live_probe(
                REPO_ROOT,
                cfg,
                redirect_override=(f"{base}/legacy/", f"{base}/docs/", 301),
                svg_urls_override=[
                    f"{base}/assets/shaft-lockup-light.svg",
                    f"{base}/assets/shaft-lockup-dark.svg",
                ],
                link_urls_override=[f"{base}/repo/shaft", f"{base}/repo/old", f"{base}/docs/"],
            )
            self.assertEqual(errs, [], errs)
            self.assertEqual(summary, {"redirects": 1, "svgs": 2, "links": 3})

    def test_e2e_mock_server_rejects_404_wrong_redirect_and_bad_svg(self) -> None:
        routes = {
            "/legacy-wrong/": (301, {"Location": "/wrong-target/"}, b"", 0.0),
            "/wrong-target/": (200, {"Content-Type": "text/html"}, b"wrong", 0.0),
            "/no-redirect/": (200, {"Content-Type": "text/html"}, b"no redirect", 0.0),
            "/bad-type.svg": (200, {"Content-Type": "text/html"}, VALID_SVG, 0.0),
            "/empty.svg": (200, {"Content-Type": "image/svg+xml"}, b"   ", 0.0),
            "/xxe.svg": (
                200,
                {"Content-Type": "image/svg+xml"},
                b'<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>',
                0.0,
            ),
            "/bad-xml.svg": (200, {"Content-Type": "image/svg+xml"}, b"<svg><unclosed>", 0.0),
        }
        with self._mock_server(routes) as (base, _):
            cfg = self._test_config()
            errs, _ = mod.run_live_probe(
                REPO_ROOT,
                cfg,
                redirect_override=(f"{base}/legacy-wrong/", f"{base}/docs/", 301),
                svg_urls_override=[
                    f"{base}/bad-type.svg",
                    f"{base}/empty.svg",
                    f"{base}/xxe.svg",
                    f"{base}/bad-xml.svg",
                ],
                link_urls_override=[f"{base}/missing-404"],
            )
            self.assertTrue(any("REDIRECT_PROBE" in e for e in errs), errs)
            self.assertTrue(any("SVG_CONTENT_TYPE" in e for e in errs), errs)
            self.assertTrue(any("SVG_EMPTY" in e for e in errs), errs)
            self.assertTrue(any("SVG_UNSAFE_XML" in e for e in errs), errs)
            self.assertTrue(any("SVG_XML" in e for e in errs), errs)
            self.assertTrue(any("LINK_STATUS" in e and "404" in e for e in errs), errs)

            no_red_errs = mod.verify_redirect_probe(f"{base}/no-redirect/", f"{base}/no-redirect/", 301, cfg)
            self.assertTrue(any("did not redirect" in e for e in no_red_errs), no_red_errs)

    def test_ssrf_defenses_block_unallowlisted_hosts_open_redirects_and_private_ips(self) -> None:
        live_cfg = mod.ProbeConfig()
        for bad_url in (
            "http://github.com/AutomatestHQ/shaft",
            "https://evil.example/payload",
            "https://169.254.169.254/latest/meta-data/",
            "https://127.0.0.1/admin",
            "https://user:pass@github.com/AutomatestHQ/shaft",
            "https://github.com:8443/AutomatestHQ/shaft",
            "https://github.com/AutomatestHQ/shaft\r\nX-Injected: 1",
            "file:///etc/passwd",
        ):
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(mod.ProbeError) as ctx:
                    mod.validate_url(bad_url, live_cfg)
                self.assertIn("SSRF_REJECT", str(ctx.exception))

        for blocked_ip in (
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "0.0.0.0",
            "::1",
            "::ffff:127.0.0.1",
            "::ffff:169.254.169.254",
            "fe80::1",
            "fc00::1",
        ):
            with self.subTest(blocked_ip=blocked_ip):
                self.assertFalse(mod.is_ip_allowed(blocked_ip, allow_loopback=False))
        self.assertTrue(mod.is_ip_allowed("140.82.121.4", allow_loopback=False))
        self.assertTrue(mod.is_ip_allowed("127.0.0.1", allow_loopback=True))

        routes = {
            "/open-redirect-meta": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b"", 0.0),
            "/open-redirect-evil": (302, {"Location": "https://evil.example/"}, b"", 0.0),
            "/loop-a": (302, {"Location": "/loop-b"}, b"", 0.0),
            "/loop-b": (302, {"Location": "/loop-a"}, b"", 0.0),
            "/hop-1": (302, {"Location": "/hop-2"}, b"", 0.0),
            "/hop-2": (302, {"Location": "/hop-3"}, b"", 0.0),
            "/hop-3": (200, {"Content-Type": "text/plain"}, b"ok", 0.0),
            "/slow": (200, {"Content-Type": "text/plain"}, b"late", 5.0),
        }
        with self._mock_server(routes) as (base, _):
            cfg = self._test_config(timeout=0.35, max_redirects=1)
            with self.assertRaises(mod.ProbeError) as ctx_meta:
                mod.fetch_url(f"{base}/open-redirect-meta", cfg)
            self.assertIn("SSRF_REJECT", str(ctx_meta.exception))

            with self.assertRaises(mod.ProbeError) as ctx_evil:
                mod.fetch_url(f"{base}/open-redirect-evil", cfg)
            self.assertIn("SSRF_REJECT", str(ctx_evil.exception))

            with self.assertRaises(mod.ProbeError) as ctx_loop:
                mod.fetch_url(f"{base}/loop-a", self._test_config(max_redirects=5))
            self.assertIn("REDIRECT_LOOP", str(ctx_loop.exception))

            with self.assertRaises(mod.ProbeError) as ctx_limit:
                mod.fetch_url(f"{base}/hop-1", cfg)
            self.assertIn("REDIRECT_LIMIT", str(ctx_limit.exception))

            with self.assertRaises(mod.ProbeError) as ctx_timeout:
                mod.fetch_url(f"{base}/slow", cfg)
            self.assertIn("HTTP_ERROR", str(ctx_timeout.exception))

    def test_cli_e2e_offline_check_deterministic_exit_codes(self) -> None:
        ok_res = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(REPO_ROOT), "--offline-check"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertIn("PROBE_OFFLINE_PASS", ok_res.stdout)

        with self._temp_repo() as root:
            readme = root / "profile" / "README.md"
            readme.write_text(
                readme.read_text(encoding="utf-8") + "\n[Rogue](https://evil.example/unallowlisted)\n",
                encoding="utf-8",
            )
            fail_res = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--root", str(root), "--offline-check"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(fail_res.returncode, 1, fail_res.stdout)
            self.assertIn("PROBE_OFFLINE_FAIL", fail_res.stderr)
            self.assertIn("SSRF_REJECT", fail_res.stderr)

    def test_adv_r1_regressions_dns_nat64_html5_comment_multiline_and_svg_edges(self) -> None:
        from unittest import mock

        # NAT64, CGNAT, 6to4-private, Teredo-private IPv6/IPv4 rejection
        for blocked in ("64:ff9b::127.0.0.1", "64:ff9b:1::10.0.0.1", "100.64.0.1", "198.18.0.1", "2002:7f00:0001::1"):
            with self.subTest(blocked=blocked):
                self.assertFalse(mod.is_ip_allowed(blocked, allow_loopback=False))

        # Mocked DNS rebinding to private IP fails closed before connect
        fake_addrinfo = [(2, 1, 6, "", ("169.254.169.254", 443))]
        with mock.patch.object(mod.socket, "getaddrinfo", return_value=fake_addrinfo):
            with self.assertRaises(mod.ProbeError) as ctx_dns:
                mod.fetch_url("https://github.com/AutomatestHQ/shaft", mod.ProbeConfig())
            self.assertIn("SSRF_REJECT", str(ctx_dns.exception))

        # Malformed IPv6 URL raises ProbeError instead of unhandled ValueError
        with self.assertRaises(mod.ProbeError):
            mod.strip_fragment("https://[bad")

        # HTML5 --!> comment bypass, multiline <a\n href>, protocol-relative, and Markdown image checks
        for snippet in (
            '<!-- hide --!><a href="https://evil.example/">x</a><!-- end -->',
            '<a\n href="https://evil.example/multiline">x</a>',
            '![rogue](https://evil.example/pic.png)',
            '<a href="//evil.example/proto-rel">x</a>',
        ):
            with self.subTest(snippet=snippet), self._temp_repo() as root:
                rd = root / "profile" / "README.md"
                rd.write_text(rd.read_text(encoding="utf-8") + f"\n{snippet}\n", encoding="utf-8")
                errs = mod.check_offline_contract(root)
                self.assertTrue(any("SSRF_REJECT" in e for e in errs), errs)

        # Backticked inline code URL does NOT cause false positive
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            rd.write_text(rd.read_text(encoding="utf-8") + "\nExample: `[x](https://evil.example/)`\n", encoding="utf-8")
            self.assertEqual(mod.check_offline_contract(root), [])

        # SVG response edge cases: BOM passes; truncated / bad UTF-8 / wrong root / missing Location fail
        ok_bom = mod.FetchResult("u", "u", 200, "image/svg+xml", b"\xef\xbb\xbf" + VALID_SVG, False)
        self.assertEqual(mod.verify_svg_response("u", ok_bom), [])

        bad_trunc = mod.FetchResult("u", "u", 200, "image/svg+xml", VALID_SVG, True)
        self.assertTrue(any("SVG_SIZE" in e for e in mod.verify_svg_response("u", bad_trunc)))

        bad_utf8 = mod.FetchResult("u", "u", 200, "image/svg+xml", b"\xff\xfe", False)
        self.assertTrue(any("SVG_UTF8" in e for e in mod.verify_svg_response("u", bad_utf8)))

        bad_root = mod.FetchResult("u", "u", 200, "image/svg+xml", b"<html/>", False)
        self.assertTrue(any("SVG_ROOT" in e for e in mod.verify_svg_response("u", bad_root)))

        routes = {"/no-loc": (301, {}, b"", 0.0)}
        with self._mock_server(routes) as (base, _):
            with self.assertRaises(mod.ProbeError) as ctx_noloc:
                mod.fetch_url(f"{base}/no-loc", self._test_config())
            self.assertIn("missing Location", str(ctx_noloc.exception))

    def test_adv_r2_nested_badge_link_unclosed_fence_badge_hygiene_and_svg_query(self) -> None:
        # P1-1: nested [![alt](badge)](https://evil.example/) must catch outer URL
        # P2-2: unclosed fenced code block must fail
        # P2-3: badge image with userinfo/non-443 port must fail
        cases = (
            ("[![b](https://img.shields.io/badge/a-b-005596?labelColor=0F172A)](https://evil.example/pwn)", "SSRF_REJECT"),
            ("```bash\n[Evil](https://evil.example/)\n", "unclosed Markdown fenced code block"),
            ("![b](https://user:pass@img.shields.io:8443/badge/a-b-005596)", "SSRF_REJECT"),
        )
        for sn, needle in cases:
            with self.subTest(needle=needle), self._temp_repo() as root:
                rd = root / "profile" / "README.md"
                rd.write_text(rd.read_text(encoding="utf-8") + f"\n{sn}\n", encoding="utf-8")
                errs = mod.check_offline_contract(root)
                self.assertTrue(any(needle in e for e in errs), errs)

        # P3-10: SVG with query string classified as SVG URL
        with self._temp_repo() as root:
            rd = root / "profile" / "README.md"
            qurl = "https://raw.githubusercontent.com/ShaftHQ/.github/main/profile/assets/shaft-lockup-light.svg?v=1"
            rd.write_text(rd.read_text(encoding="utf-8") + f'\n<img src="{qurl}" alt="q">\n', encoding="utf-8")
            _, svgs, _ = mod.extract_probe_targets(root)
            self.assertIn(qurl, svgs)


if __name__ == "__main__":
    unittest.main()
