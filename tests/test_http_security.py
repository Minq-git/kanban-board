"""Security, HTTP header, CSRF, taxonomy API, and avatar route tests."""

from __future__ import annotations

import http.client
import json
import secrets
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

from kanban_board import BoardConfig, KanbanRouter, RoadmapStore, serve_board
from kanban_board.__main__ import main as kanban_cli_main
from kanban_board.http import DEFAULT_CSRF_HEADER, is_valid_host_header


def _assert_security_headers(
    case: unittest.TestCase, headers: dict[str, str]
) -> None:
    lowered = {k.lower(): v for k, v in headers.items()}
    case.assertEqual(lowered.get("x-content-type-options"), "nosniff")
    case.assertEqual(lowered.get("x-frame-options"), "DENY")
    case.assertEqual(lowered.get("referrer-policy"), "no-referrer")
    csp = lowered.get("content-security-policy", "")
    case.assertIn("default-src 'self'", csp)
    case.assertIn("connect-src 'self'", csp)
    case.assertIn("img-src 'self' data: blob:", csp)
    case.assertIn("frame-ancestors 'none'", csp)


def _post_json(
    url: str,
    payload: Any,
    *,
    headers: dict[str, str] | None = None,
    raw_bytes: bytes | None = None,
) -> tuple[int, dict[str, Any]]:
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 80
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    data = (
        raw_bytes
        if raw_bytes is not None
        else json.dumps(payload).encode("utf-8")
    )
    req_hdrs = {"Content-Type": "application/json"}
    if headers:
        req_hdrs.update(headers)
    conn = http.client.HTTPConnection(host, port, timeout=2.0)
    try:
        conn.request("POST", path, body=data, headers=req_hdrs)
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        return resp.status, json.loads(body) if body.startswith("{") else {}
    finally:
        conn.close()


def _raw_http(
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    host_override: str | None = None,
) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2.0)
    try:
        req_hdrs = dict(headers or {})
        if host_override is not None:
            req_hdrs["Host"] = host_override
        conn.request(method, path, body=body, headers=req_hdrs)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


class TestHttpSecurity(unittest.TestCase):
    def test_host_header_and_non_loopback_auth_enforcement(self) -> None:
        self.assertTrue(
            is_valid_host_header(
                "127.0.0.1:8787", bind_host="127.0.0.1", port=8787
            )
        )
        self.assertTrue(
            is_valid_host_header(
                "localhost:8787", bind_host="127.0.0.1", port=8787
            )
        )
        self.assertTrue(
            is_valid_host_header("[::1]:8787", bind_host="127.0.0.1", port=8787)
        )
        self.assertFalse(
            is_valid_host_header(
                "evil.example:8787", bind_host="127.0.0.1", port=8787
            )
        )
        self.assertFalse(
            is_valid_host_header(
                "127.0.0.1:9999", bind_host="127.0.0.1", port=8787
            )
        )
        self.assertFalse(
            is_valid_host_header("127.0.0.1", bind_host="127.0.0.1", port=8787)
        )
        self.assertFalse(
            is_valid_host_header(None, bind_host="127.0.0.1", port=8787)
        )

        with tempfile.TemporaryDirectory() as tmp:
            store = RoadmapStore(Path(tmp) / "roadmap.json", Path(tmp))
            with self.assertRaises(ValueError):
                serve_board(store, host="0.0.0.0", port=0)  # noqa: S104
            self.assertEqual(
                kanban_cli_main(
                    [
                        "--file",
                        str(Path(tmp) / "roadmap.json"),
                        "--host",
                        "0.0.0.0",  # noqa: S104
                    ]
                ),
                2,
            )

    def test_lan_token_isolation_body_limits_and_dns_rebinding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = RoadmapStore(
                Path(tmp) / "roadmap.json",
                Path(tmp),
                BoardConfig(project="SecLab", item_prefix="SEC"),
            )
            store.upsert_item({"title": "Item 1", "status": "planned"})

            # Non-loopback requires auth on /api/* & hides token from HTML.
            lan_secret = secrets.token_urlsafe(16)
            lan_srv = serve_board(
                store,
                host="0.0.0.0",  # noqa: S104
                port=0,
                auth_token=lan_secret,
            )
            lan_port = lan_srv.server_port
            lan_thread = threading.Thread(
                target=lan_srv.serve_forever, daemon=True
            )
            lan_thread.start()
            try:
                st_html, html_bytes = _raw_http(lan_port, "GET", "/")
                self.assertEqual(st_html, 200)
                self.assertNotIn(lan_secret, html_bytes.decode("utf-8"))

                st_asset, _ = _raw_http(
                    lan_port, "GET", "/api/roadmap/assets/board/board.js"
                )
                self.assertEqual(st_asset, 200)

                st_unauth, _ = _raw_http(lan_port, "GET", "/api/roadmap")
                self.assertEqual(st_unauth, 401)
                st_av_unauth, _ = _raw_http(
                    lan_port, "GET", "/api/roadmap/avatar/octocat"
                )
                self.assertEqual(st_av_unauth, 401)

                st_auth, api_bytes = _raw_http(
                    lan_port,
                    "GET",
                    "/api/roadmap",
                    headers={"Authorization": f"Bearer {lan_secret}"},
                )
                self.assertEqual(st_auth, 200)
                self.assertEqual(len(json.loads(api_bytes)["items"]), 1)
            finally:
                lan_srv.shutdown()
                lan_srv.server_close()
                lan_thread.join(timeout=2.0)

            # Loopback enforces Host header, body bounds (413/400), & limit.
            srv = serve_board(store, host="127.0.0.1", port=0)
            port = srv.server_port
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                st_rebind, _ = _raw_http(
                    port,
                    "GET",
                    "/api/roadmap",
                    host_override=f"evil.example:{port}",
                )
                self.assertEqual(st_rebind, 403)

                st_arr, _ = _raw_http(
                    port,
                    "POST",
                    "/api/roadmap/items",
                    body=b"[]",
                    headers={
                        "Content-Type": "application/json",
                        DEFAULT_CSRF_HEADER: srv.csrf_token,
                    },
                )
                self.assertEqual(st_arr, 400)

                raw_req = (
                    f"POST /api/roadmap/items HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    "Content-Type: application/json\r\n"
                    f"{DEFAULT_CSRF_HEADER}: {srv.csrf_token}\r\n"
                    "Content-Length: 5000000\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                with socket.create_connection(
                    ("127.0.0.1", port), timeout=2.0
                ) as sock:
                    sock.sendall(raw_req)
                    status_line = sock.recv(128).decode(
                        "ascii", errors="replace"
                    )
                self.assertIn("413", status_line)

                st_lim, lim_body = _raw_http(
                    port, "GET", "/api/roadmap/commits?limit=999999"
                )
                self.assertEqual(st_lim, 200)
                self.assertLessEqual(len(json.loads(lim_body)["commits"]), 500)
            finally:
                srv.shutdown()
                srv.server_close()
                thread.join(timeout=2.0)

    def test_csrf_origin_headers_and_taxonomy_post(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = RoadmapStore(
                Path(tmp) / "roadmap.json",
                Path(tmp),
                BoardConfig(project="TestApp", item_prefix="APP"),
            )
            server = serve_board(
                store,
                host="127.0.0.1",
                port=0,
                auth_token="test-token-12345",  # noqa: S106
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_port
                base = f"http://127.0.0.1:{port}"
                conn = http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=2.0
                )
                try:
                    conn.request("GET", "/")
                    resp = conn.getresponse()
                    _assert_security_headers(self, dict(resp.getheaders()))
                    html_text = resp.read().decode("utf-8")
                    self.assertIn("test-token-12345", html_text)
                finally:
                    conn.close()

                # Reject missing CSRF token.
                code, _ = _post_json(
                    f"{base}/api/roadmap/taxonomy",
                    {
                        "action": "upsert",
                        "kind": "category",
                        "name": "Ops",
                        "color": "#22c55e",
                    },
                )
                self.assertEqual(code, 403)

                # Reject cross-origin Origin header.
                code, _ = _post_json(
                    f"{base}/api/roadmap/taxonomy",
                    {
                        "action": "upsert",
                        "kind": "category",
                        "name": "Ops",
                        "color": "#22c55e",
                    },
                    headers={
                        "X-Kanban-Token": "test-token-12345",
                        "Origin": "https://evil.example",
                    },
                )
                self.assertEqual(code, 403)

                # Reject wrong Content-Type & oversized body.
                code, _ = _post_json(
                    f"{base}/api/roadmap/taxonomy",
                    {},
                    headers={
                        "X-Kanban-Token": "test-token-12345",
                        "Content-Type": "text/plain",
                    },
                )
                self.assertEqual(code, 415)

                # Reject NaN non-finite JSON.
                code, _ = _post_json(
                    f"{base}/api/roadmap/items",
                    {},
                    headers={"X-Kanban-Token": "test-token-12345"},
                    raw_bytes=b'{"title": NaN}',
                )
                self.assertEqual(code, 400)

                # Valid CSRF taxonomy mutation succeeds.
                code, res = _post_json(
                    f"{base}/api/roadmap/taxonomy",
                    {
                        "action": "upsert",
                        "kind": "type",
                        "label": "Spike",
                        "color": "#ec4899",
                    },
                    headers={"X-Kanban-Token": "test-token-12345"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertTrue(
                    any(t["id"] == "spike" for t in res["board"]["types"])
                )

                # Built-in bug deletion is rejected cleanly with 400.
                code, err_res = _post_json(
                    f"{base}/api/roadmap/taxonomy",
                    {"action": "delete", "kind": "type", "id": "bug"},
                    headers={"X-Kanban-Token": "test-token-12345"},
                )
                self.assertEqual(code, 400)
                self.assertFalse(err_res["ok"])
            finally:
                server.shutdown()
                server.server_close()

    def test_avatar_route_validation_fallback_and_remote_proxy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = RoadmapStore(Path(tmp) / "roadmap.json", Path(tmp))
            router = KanbanRouter(store, fetch_remote_avatars=False)

            # Traversal / malformed handles rejected.
            for bad in ("", "../etc", "user/repo", "bad handle", "-leading"):
                res = router.handle_get(f"/api/roadmap/avatar/{bad}")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res[0], 404)

            # Valid handles & [bot] render clean deterministic SVG fallback.
            ok = router.handle_get("/api/roadmap/avatar/Minq-git")
            self.assertIsNotNone(ok)
            assert ok is not None
            self.assertEqual(ok[0], 200)
            self.assertIn("image/svg+xml", ok[1])
            self.assertIn(b">MG<", ok[2])

            bot = router.handle_get("/api/roadmap/avatar/dependabot[bot]")
            self.assertIsNotNone(bot)
            assert bot is not None
            self.assertEqual(bot[0], 200)
            self.assertIn(b">DE<", bot[2])

            # Remote fetch mock returns image bytes and caches in memory.
            remote_router = KanbanRouter(store, fetch_remote_avatars=True)
            fake_png = b"\x89PNG\r\n\x1a\nfake-png"
            with patch(
                "kanban_board.http._fetch_remote_github_avatar",
                return_value=("image/png", fake_png),
            ) as mock_fetch:
                r1 = remote_router.handle_get("/api/roadmap/avatar/octocat")
                r2 = remote_router.handle_get("/api/roadmap/avatar/octocat")
                self.assertIsNotNone(r1)
                self.assertIsNotNone(r2)
                assert r1 is not None and r2 is not None
                self.assertEqual(
                    (r1[0], r1[1], r1[2]), (200, "image/png", fake_png)
                )
                self.assertEqual(r2[2], fake_png)
                self.assertEqual(mock_fetch.call_count, 1)
