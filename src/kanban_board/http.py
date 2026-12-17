"""HTTP router, HTML renderer, and standalone server for ``kanban_board``.

Host web apps can embed :class:`KanbanRouter` into any HTTP handler with a
few lines of glue, or launch a zero-dependency standalone server via
:func:`serve_board` (or ``python -m kanban_board``).
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import html
import http.client
import json
import logging
import re
import secrets
import ssl
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast, NoReturn, Protocol
from urllib.parse import parse_qs, unquote, urlparse, urlsplit

from kanban_board.assets import (
    board_template_mtime_ns,
    DEFAULT_FAVICON_LINK,
    is_static_asset_path,
    read_board_template,
    resolve_static_asset,
)
from kanban_board.store import (
    BoardConfig,
    DEFAULT_COLOR_PALETTE,
    DEFAULT_COLUMNS,
    RoadmapStore,
)

logger = logging.getLogger(__name__)

DEFAULT_CSRF_HEADER = "X-Kanban-Token"
MAX_POST_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB cap for roadmap board payloads
HTTP_SOCKET_TIMEOUT_S = 10.0
_MAX_AVATAR_BYTES = 128 * 1024
_AVATAR_CACHE_TTL_S = 3600.0
_AVATAR_CACHE_MAX = 64
_GITHUB_HANDLE_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?(?:\[bot\])?$"
)
_AVATAR_HOSTS: frozenset[str] = frozenset({"avatars.githubusercontent.com"})

DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self' data: blob:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)
HTTP_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", DEFAULT_CSP),
)
_LOOPBACK_HOSTS: frozenset[str] = frozenset(
    {"127.0.0.1", "localhost", "::1", "[::1]"}
)
_WILDCARD_HOSTS: frozenset[str] = frozenset(
    {"0.0.0.0", "::", ""}  # noqa: S104
)


def is_loopback_host(host: str) -> bool:
    """Return True when ``host`` refers to a local loopback interface."""
    return host.strip().lower() in _LOOPBACK_HOSTS


def _split_host_header(raw_host: str) -> tuple[str, int | None] | None:
    """Parse an HTTP ``Host`` header into ``(hostname_lower, port)``."""
    cleaned = raw_host.strip()
    if not cleaned or any(c.isspace() or c in "/@\\" for c in cleaned):
        return None
    if cleaned.startswith("["):
        end = cleaned.find("]")
        if end < 0:
            return None
        host_part = cleaned[: end + 1].lower()
        rest = cleaned[end + 1 :]
        if not rest:
            return host_part, None
        if not rest.startswith(":"):
            return None
        port_s = rest[1:]
    elif ":" in cleaned:
        host_part, port_s = cleaned.rsplit(":", 1)
        host_part = host_part.lower()
        if not host_part or ":" in host_part:
            return None
    else:
        return cleaned.lower(), None

    if not port_s.isdigit():
        return None
    port = int(port_s)
    if not (1 <= port <= 65535):
        return None
    return host_part, port


def is_valid_host_header(
    host_header: str | None, *, bind_host: str, port: int
) -> bool:
    """Validate ``Host`` header against bound host/port (anti DNS-rebinding)."""
    if not host_header:
        return False
    parsed = _split_host_header(host_header)
    if parsed is None:
        return False
    hostname, hdr_port = parsed
    if hdr_port is not None:
        if hdr_port != port:
            return False
    elif port not in (80, 443):
        return False

    bind_norm = bind_host.strip().lower()
    if bind_norm in _LOOPBACK_HOSTS:
        return hostname in _LOOPBACK_HOSTS
    if bind_norm in _WILDCARD_HOSTS:
        return True
    allowed = _LOOPBACK_HOSTS | {bind_norm, f"[{bind_norm}]"}
    return hostname in allowed


class _HeaderLookup(Protocol):
    """Minimal header mapping interface matching ``email.message.Message``."""

    def get(self, name: str, failobj: Any = None) -> Any:
        """Return header value for ``name`` or ``failobj``."""
        ...


def is_same_origin_request(
    headers: _HeaderLookup,
    *,
    host_header: str,
    bind_host: str,
    port: int,
) -> bool:
    """Check ``Sec-Fetch-Site``, ``Origin``, and ``Referer`` are same-origin."""
    sfs = (headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sfs and sfs not in ("same-origin", "none"):
        return False

    expected_netloc = host_header.strip().lower()
    for header_name in ("Origin", "Referer"):
        value = (headers.get(header_name) or "").strip()
        if not value:
            continue
        if header_name == "Origin" and value.lower() == "null":
            return False
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return False
        if parts.netloc.lower() != expected_netloc:
            return False
        return is_valid_host_header(
            parts.netloc, bind_host=bind_host, port=port
        )
    return True


def is_json_content_type(content_type: str | None) -> bool:
    """Return True when ``Content-Type`` has media type ``application/json``."""
    media = (content_type or "").split(";", 1)[0].strip().lower()
    return media == "application/json"


def extract_request_token(
    headers: _HeaderLookup, header_name: str = DEFAULT_CSRF_HEADER
) -> str:
    """Extract CSRF/auth token from custom header or Bearer Authorization."""
    direct = (headers.get(header_name) or "").strip()
    if direct:
        return direct
    auth = (headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def verify_request_token(provided: str, expected: str) -> bool:
    """Constant-time comparison of provided vs expected request token."""
    return bool(provided and expected) and hmac.compare_digest(
        provided, expected
    )


def render_board_html(
    config: BoardConfig,
    *,
    head_extra: str | None = None,
    shell_start: str = "",
    shell_end: str = "",
    csrf_token: str = "",
    csrf_header: str = DEFAULT_CSRF_HEADER,
) -> bytes:
    """Render the Kanban UI template with project config and optional shell."""
    template = read_board_template()
    js_config = json.dumps(
        {
            "project": config.project,
            "itemPrefix": config.normalized_prefix("feature"),
            "bugPrefix": config.normalized_prefix("bug"),
            "dataLabel": config.data_label,
            "apiPrefix": config.api_prefix,
            "columns": list(DEFAULT_COLUMNS),
            "suggestedPhases": list(config.suggested_phases),
            "suggestedCategories": list(config.suggested_categories),
            "suggestedTags": list(config.suggested_tags),
            "csrfToken": csrf_token,
            "csrfHeader": csrf_header,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    standalone = not (shell_start or shell_end)
    page_title = html.escape(f"{config.project} — Roadmap & Bug Tracker")
    asset_prefix = html.escape(f"{config.api_prefix.rstrip('/')}/assets")

    rendered = (
        template.replace("__PAGE_TITLE__", page_title)
        .replace(
            "<!-- __HEAD_EXTRA__ -->",
            DEFAULT_FAVICON_LINK if head_extra is None else head_extra,
        )
        .replace("__ASSET_PREFIX__", asset_prefix)
        .replace("__BODY_CLASS__", "kb-standalone" if standalone else "")
        .replace("<!-- __SHELL_START__ -->", shell_start)
        .replace("<!-- __SHELL_END__ -->", shell_end)
        .replace("__KANBAN_CONFIG_JSON__", js_config)
    )
    return rendered.encode("utf-8")


def _render_avatar_fallback_svg(handle: str) -> tuple[str, bytes]:
    """Generate a crisp deterministic SVG initials badge for a contributor."""
    clean = re.sub(r"\[bot\]$", "", handle, flags=re.IGNORECASE).strip("-")
    parts = [p for p in clean.split("-") if p]
    if len(parts) >= 2:
        initials = (parts[0][0] + parts[1][0]).upper()
    elif clean:
        initials = clean[:2].upper()
    else:
        initials = "?"
    digest = hashlib.sha256(handle.lower().encode("utf-8")).digest()
    bg = DEFAULT_COLOR_PALETTE[digest[0] % len(DEFAULT_COLOR_PALETTE)]
    safe_initials = html.escape(initials)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="32" fill="{bg}"/>'
        '<text x="32" y="40" text-anchor="middle" fill="#0b0f17" '
        'font-family="ui-sans-serif,system-ui,sans-serif" font-size="24" '
        f'font-weight="800">{safe_initials}</text>'
        "</svg>"
    )
    return "image/svg+xml; charset=utf-8", svg.encode("utf-8")


def _is_allowed_avatar_host(hostname: str | None) -> bool:
    """Permit strictly GitHub avatar hosts over HTTPS."""
    host_low = (hostname or "").strip().lower()
    return host_low in _AVATAR_HOSTS or (
        host_low.endswith(".githubusercontent.com")
        and host_low.startswith("avatars")
    )


def _follow_avatar_redirect(
    location: str, fallback_host: str
) -> tuple[str, str] | None:
    parsed = urlsplit(location)
    if parsed.scheme != "https" or not _is_allowed_avatar_host(parsed.hostname):
        return None
    next_host = parsed.hostname or fallback_host
    next_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    return next_host, next_path


def _fetch_remote_github_avatar(handle: str) -> tuple[str, bytes] | None:
    """Fetch a small contributor profile image from GitHub over TLS."""
    if not _GITHUB_HANDLE_RE.match(handle) or handle.lower().endswith("[bot]"):
        return None
    tls_ctx = ssl.create_default_context()
    tls_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    host = "avatars.githubusercontent.com"
    req_path = f"/{handle}?s=64"
    headers = {
        "User-Agent": "kanban-board/1",
        "Accept": "image/png,image/jpeg,image/webp,image/*",
    }
    for _hop in range(3):
        conn: http.client.HTTPSConnection | None = None
        try:
            conn = http.client.HTTPSConnection(
                host, timeout=2.0, context=tls_ctx
            )
            conn.request("GET", req_path, headers=headers)
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = (resp.getheader("Location") or "").strip()
                resp.read()
                hop = _follow_avatar_redirect(loc, host)
                if hop is None:
                    return None
                host, req_path = hop
                continue
            if resp.status != HTTPStatus.OK:
                return None
            ctype = (
                (resp.getheader("Content-Type") or "")
                .split(";", 1)[0]
                .strip()
                .lower()
            )
            if not ctype.startswith("image/") or ctype == "image/svg+xml":
                return None
            data = resp.read(_MAX_AVATAR_BYTES + 1)
            if not data or len(data) > _MAX_AVATAR_BYTES:
                return None
            return ctype, data
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            logger.debug("Avatar fetch failed for %s: %s", handle, exc)
            return None
        finally:
            if conn is not None:
                with contextlib.suppress(OSError):
                    conn.close()
    return None


class KanbanRouter:
    """Embeddable thread-safe GET/POST router for a :class:`RoadmapStore`."""

    def __init__(
        self,
        store: RoadmapStore,
        *,
        page_paths: tuple[str, ...] | None = None,
        head_extra: str | None = None,
        shell_start: str = "",
        shell_end: str = "",
        csrf_token: str = "",
        csrf_header: str = DEFAULT_CSRF_HEADER,
        fetch_remote_avatars: bool = True,
    ) -> None:
        """Initialize the embeddable Kanban HTTP router."""
        self.store = store
        self.config = store.config
        self._lock = threading.Lock()
        self._api_prefix = self.config.api_prefix.rstrip("/")
        self._asset_prefix = f"{self._api_prefix}/assets"
        self._page_paths = page_paths or (self.config.page_path,)
        self._head_extra = head_extra
        self._shell_start = shell_start
        self._shell_end = shell_end
        self._csrf_token = csrf_token
        self._csrf_header = csrf_header
        self._fetch_remote_avatars = fetch_remote_avatars
        self._avatar_cache: dict[str, tuple[str, bytes, float]] = {}
        self._cached_mtime_ns: int = -1
        self._html_bytes: bytes = b""

    def _get_avatar(self, raw_handle: str) -> tuple[int, str, bytes]:
        """Serve a cached/fetched GitHub avatar or clean SVG fallback."""
        handle = raw_handle.strip().lstrip("@")
        if not _GITHUB_HANDLE_RE.match(handle):
            return (
                int(HTTPStatus.NOT_FOUND),
                "text/plain; charset=utf-8",
                b"Invalid contributor handle",
            )
        key = handle.lower()
        now = time.monotonic()
        with self._lock:
            cached = self._avatar_cache.get(key)
            if cached is not None and (now - cached[2]) < _AVATAR_CACHE_TTL_S:
                return int(HTTPStatus.OK), cached[0], cached[1]

        fetched = (
            _fetch_remote_github_avatar(handle)
            if self._fetch_remote_avatars
            else None
        )
        mime, body = fetched or _render_avatar_fallback_svg(handle)
        with self._lock:
            if len(self._avatar_cache) >= _AVATAR_CACHE_MAX:
                oldest_key = min(
                    self._avatar_cache, key=lambda k: self._avatar_cache[k][2]
                )
                self._avatar_cache.pop(oldest_key, None)
            self._avatar_cache[key] = (mime, body, time.monotonic())
        return int(HTTPStatus.OK), mime, body

    def _get_html_bytes(self) -> bytes:
        """Render and cache board HTML, refreshing if template changes."""
        mtime_ns = board_template_mtime_ns()
        if not self._html_bytes or mtime_ns != self._cached_mtime_ns:
            self._html_bytes = render_board_html(
                self.config,
                head_extra=self._head_extra,
                shell_start=self._shell_start,
                shell_end=self._shell_end,
                csrf_token=self._csrf_token,
                csrf_header=self._csrf_header,
            )
            self._cached_mtime_ns = mtime_ns
        return self._html_bytes

    def handle_get(self, raw_path: str) -> tuple[int, str, bytes] | None:
        """Handle a GET request if it matches a board page or API endpoint."""
        parsed = urlparse(raw_path)
        path = parsed.path

        if path in self._page_paths:
            return (
                int(HTTPStatus.OK),
                "text/html; charset=utf-8",
                self._get_html_bytes(),
            )

        static_asset = resolve_static_asset(
            path, asset_prefix=self._asset_prefix
        )
        if static_asset is not None:
            content_type, body = static_asset
            return int(HTTPStatus.OK), content_type, body

        if path == self._api_prefix:
            with self._lock:
                board = self.store.load()
            return (
                int(HTTPStatus.OK),
                "application/json",
                json.dumps(board).encode("utf-8"),
            )

        if path == f"{self._api_prefix}/commits":
            qs = parse_qs(parsed.query)
            raw_limit = (qs.get("limit") or ["80"])[0]
            try:
                limit = max(1, min(500, int(raw_limit)))
            except ValueError:
                limit = 80
            payload = self.store.recent_commits(limit=limit)
            return (
                int(HTTPStatus.OK),
                "application/json",
                json.dumps(payload).encode("utf-8"),
            )

        avatar_prefix = f"{self._api_prefix}/avatar/"
        if path.startswith(avatar_prefix):
            raw_handle = unquote(path[len(avatar_prefix) :])
            return self._get_avatar(raw_handle)

        return None

    def _handle_taxonomy_post(
        self, data: dict[str, Any]
    ) -> tuple[int, str, bytes]:
        """Handle ``POST <api>/taxonomy`` mutations."""
        action = str(data.get("action", "upsert")).strip().lower()
        kind = str(data.get("kind", "")).strip().lower()
        try:
            with self._lock:
                if action == "delete":
                    res = self.store.delete_taxonomy_entry(kind, data)
                elif action == "upsert":
                    res = self.store.save_taxonomy_entry(kind, data)
                else:
                    raise ValueError(f"Unsupported taxonomy action: {action!r}")
        except ValueError as exc:
            return (
                int(HTTPStatus.BAD_REQUEST),
                "application/json",
                json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"),
            )
        return (
            int(HTTPStatus.OK),
            "application/json",
            json.dumps({"ok": True, **res}).encode("utf-8"),
        )

    def handle_post(
        self, raw_path: str, data: dict[str, Any]
    ) -> tuple[int, str, bytes] | None:
        """Handle a JSON POST request if it matches a board API endpoint."""
        path = urlparse(raw_path).path

        if path == self._api_prefix:
            with self._lock:
                saved = self.store.save(data)
            return (
                int(HTTPStatus.OK),
                "application/json",
                json.dumps({"ok": True, "board": saved}).encode("utf-8"),
            )

        if path == f"{self._api_prefix}/items":
            with self._lock:
                res = self.store.upsert_item(data)
            return (
                int(HTTPStatus.OK),
                "application/json",
                json.dumps({"ok": True, **res}).encode("utf-8"),
            )

        if path == f"{self._api_prefix}/items/delete":
            item_id = str(data.get("id", "")).strip()
            with self._lock:
                res = self.store.delete_item(item_id)
            return (
                int(HTTPStatus.OK),
                "application/json",
                json.dumps({"ok": True, **res}).encode("utf-8"),
            )

        if path == f"{self._api_prefix}/taxonomy":
            return self._handle_taxonomy_post(data)

        return None


def _reject_nonfinite_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Non-finite JSON constant not allowed: {token}")


class KanbanHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server carrying board routing and security state."""

    csrf_token: str = ""
    router: KanbanRouter
    bind_host: str = "127.0.0.1"
    bind_port: int = 8787
    loopback_only: bool = True
    api_prefix: str = "/api/roadmap"


class _KanbanRequestHandler(BaseHTTPRequestHandler):
    """Hardened HTTP request handler for :class:`KanbanHTTPServer`."""

    timeout = HTTP_SOCKET_TIMEOUT_S

    def _kanban_server(self) -> KanbanHTTPServer:
        return cast(KanbanHTTPServer, self.server)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        del format, args

    def _write(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for hdr_name, hdr_val in HTTP_SECURITY_HEADERS:
            self.send_header(hdr_name, hdr_val)
        self.end_headers()
        with contextlib.suppress(
            BrokenPipeError, ConnectionResetError, ConnectionAbortedError
        ):
            self.wfile.write(body)

    def _drain_small_body(self) -> None:
        if self.command != "POST":
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        if 0 < length <= 4096:
            with contextlib.suppress(OSError):
                self.rfile.read(length)

    def _write_json_err(
        self, status: int, message: str, *, drain_body: bool = False
    ) -> None:
        if drain_body:
            self._drain_small_body()
        self._write(
            status,
            "application/json",
            json.dumps({"ok": False, "error": message}).encode("utf-8"),
        )

    def _bound_port(self) -> int:
        srv = self._kanban_server()
        addr = srv.server_address
        return int(addr[1]) if isinstance(addr, tuple) else srv.bind_port

    def _check_host(self) -> str | None:
        srv = self._kanban_server()
        host_hdr = self.headers.get("Host")
        if not is_valid_host_header(
            host_hdr, bind_host=srv.bind_host, port=self._bound_port()
        ):
            self._write_json_err(
                int(HTTPStatus.FORBIDDEN),
                "Invalid Host header",
                drain_body=True,
            )
            return None
        return host_hdr or ""

    def _validate_post_security(self) -> bool:
        srv = self._kanban_server()
        host_hdr = self._check_host()
        if host_hdr is None:
            return False
        if not is_same_origin_request(
            self.headers,
            host_header=host_hdr,
            bind_host=srv.bind_host,
            port=self._bound_port(),
        ):
            self._write_json_err(
                int(HTTPStatus.FORBIDDEN),
                "Cross-origin POST request rejected",
                drain_body=True,
            )
            return False
        if not is_json_content_type(self.headers.get("Content-Type")):
            self._write_json_err(
                int(HTTPStatus.UNSUPPORTED_MEDIA_TYPE),
                "Content-Type must be application/json",
                drain_body=True,
            )
            return False
        provided = extract_request_token(self.headers, DEFAULT_CSRF_HEADER)
        if not verify_request_token(provided, srv.csrf_token):
            self._write_json_err(
                int(HTTPStatus.FORBIDDEN),
                "Missing or invalid CSRF/auth token",
                drain_body=True,
            )
            return False
        return True

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._write_json_err(
                int(HTTPStatus.BAD_REQUEST), "Invalid Content-Length"
            )
            return None
        if length < 0:
            self._write_json_err(
                int(HTTPStatus.BAD_REQUEST), "Invalid Content-Length"
            )
            return None
        if length > MAX_POST_BODY_BYTES:
            self._write_json_err(
                int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
                f"Request body exceeds {MAX_POST_BODY_BYTES} byte limit",
            )
            return None
        try:
            raw = self.rfile.read(length) if length > 0 else b"{}"
        except (TimeoutError, OSError):
            self._write_json_err(
                int(HTTPStatus.REQUEST_TIMEOUT),
                "Timed out reading request body",
            )
            return None
        try:
            data = json.loads(
                raw.decode("utf-8"),
                parse_constant=_reject_nonfinite_json_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            self._write_json_err(int(HTTPStatus.BAD_REQUEST), str(exc))
            return None
        if not isinstance(data, dict):
            self._write_json_err(
                int(HTTPStatus.BAD_REQUEST), "JSON payload must be an object"
            )
            return None
        return data

    def do_GET(self) -> None:
        """Serve board pages, static assets, and read-only API endpoints."""
        if self._check_host() is None:
            return
        srv = self._kanban_server()
        path = urlparse(self.path).path
        asset_prefix = f"{srv.api_prefix}/assets"
        if (
            not srv.loopback_only
            and not is_static_asset_path(path, asset_prefix=asset_prefix)
            and (
                path == srv.api_prefix or path.startswith(f"{srv.api_prefix}/")
            )
        ):
            provided = extract_request_token(self.headers, DEFAULT_CSRF_HEADER)
            if not verify_request_token(provided, srv.csrf_token):
                self._write_json_err(
                    int(HTTPStatus.UNAUTHORIZED),
                    "Missing or invalid authentication token",
                )
                return

        result = srv.router.handle_get(self.path)
        if result is not None:
            self._write(*result)
            return
        self._write(int(HTTPStatus.NOT_FOUND), "text/plain", b"Not Found")

    def do_POST(self) -> None:
        """Serve authenticated same-origin JSON mutation endpoints."""
        if not self._validate_post_security():
            return
        data = self._read_json_body()
        if data is None:
            return
        result = self._kanban_server().router.handle_post(self.path, data)
        if result is not None:
            self._write(*result)
            return
        self._write(
            int(HTTPStatus.NOT_FOUND),
            "application/json",
            b'{"ok":false}',
        )


def serve_board(
    store: RoadmapStore,
    *,
    host: str = "127.0.0.1",
    port: int = 8787,
    open_browser: bool = False,
    auth_token: str | None = None,
) -> KanbanHTTPServer:
    """Create and start a standalone HTTP server for a project Kanban board.

    Args:
        store: Project-local :class:`RoadmapStore`.
        host: Bind address (default ``127.0.0.1``).
        port: TCP listening port (default ``8787``).
        open_browser: Whether to open the board URL in the default browser.
        auth_token: Optional shared secret token (required when binding to a
            non-loopback interface; auto-generated per run on loopback).

    Returns:
        Running :class:`KanbanHTTPServer` instance (call ``serve_forever``).

    Raises:
        ValueError: If binding to a non-loopback host without ``auth_token``.
    """
    loopback_only = is_loopback_host(host)
    cleaned_token = (auth_token or "").strip()
    if not loopback_only and not cleaned_token:
        raise ValueError(
            f"Refusing to bind non-loopback host '{host}' without an explicit "
            "auth_token. Prefer 127.0.0.1 with SSH port-forwarding, or supply "
            "--auth-token / KANBAN_AUTH_TOKEN."
        )
    if not loopback_only:
        logger.warning(
            "Binding Kanban board to non-loopback host '%s' with bearer/header "
            "token auth on /api/*; prefer 127.0.0.1 + SSH tunnel over LAN.",
            host,
        )

    effective_token = cleaned_token or secrets.token_urlsafe(32)
    embedded_token = effective_token if loopback_only else ""
    router = KanbanRouter(
        store,
        page_paths=("/", "/index.html", "/roadmap"),
        csrf_token=embedded_token,
        csrf_header=DEFAULT_CSRF_HEADER,
    )

    server = KanbanHTTPServer((host, port), _KanbanRequestHandler)
    server.csrf_token = effective_token
    server.router = router
    server.bind_host = host
    server.bind_port = port
    server.loopback_only = loopback_only
    server.api_prefix = store.config.api_prefix.rstrip("/")
    if open_browser:
        webbrowser.open(f"http://{host}:{server.server_address[1]}/")
    return server
