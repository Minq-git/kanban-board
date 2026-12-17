"""Explicit allowlisted static-asset registry for ``kanban_board``.

Separates packaged frontend asset resolution from HTTP routing so that no
request path can traverse outside ``src/kanban_board/static/`` and every
browser-served asset is explicitly registered and synchronized with package
metadata. Assets are served under ``<api_prefix>/assets/...`` (plus
``/favicon.svg`` for standalone servers) so embedded host apps never suffer
``/static/`` namespace collisions.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

STATIC_ROOT = Path(__file__).with_name("static")
BOARD_TEMPLATE_PATH = STATIC_ROOT / "board" / "index.html"
DEFAULT_ASSET_PREFIX = "/api/roadmap/assets"
DEFAULT_FAVICON_LINK = (
    '<link rel="icon" type="image/svg+xml" href="/favicon.svg" />'
)

# Explicit relative asset key under <api_prefix>/assets ->
# (relative path under static/, Content-Type).
STATIC_ASSET_ROUTES: dict[str, tuple[str, str]] = {
    "shared/favicon.svg": (
        "shared/favicon.svg",
        "image/svg+xml; charset=utf-8",
    ),
    "shared/shared.css": (
        "shared/shared.css",
        "text/css; charset=utf-8",
    ),
    "shared/shared.js": (
        "shared/shared.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board.css": (
        "board/board.css",
        "text/css; charset=utf-8",
    ),
    "board/board-data.json": (
        "board/board-data.json",
        "application/json; charset=utf-8",
    ),
    "board/board-state.js": (
        "board/board-state.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board-markdown.js": (
        "board/board-markdown.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board-render.js": (
        "board/board-render.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board-modal.js": (
        "board/board-modal.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board-taxonomy.js": (
        "board/board-taxonomy.js",
        "text/javascript; charset=utf-8",
    ),
    "board/board.js": (
        "board/board.js",
        "text/javascript; charset=utf-8",
    ),
}


def _match_route_key(
    route_path: str, *, asset_prefix: str = DEFAULT_ASSET_PREFIX
) -> str | None:
    """Map an incoming URL path to an allowlisted key or ``None``."""
    if route_path == "/favicon.svg":
        return "shared/favicon.svg"
    prefix = f"{asset_prefix.rstrip('/')}/"
    if not route_path.startswith(prefix):
        return None
    rel_key = route_path[len(prefix) :]
    return rel_key if rel_key in STATIC_ASSET_ROUTES else None


def is_static_asset_path(
    route_path: str, *, asset_prefix: str = DEFAULT_ASSET_PREFIX
) -> bool:
    """Return True when ``route_path`` matches an allowlisted static asset."""
    return _match_route_key(route_path, asset_prefix=asset_prefix) is not None


def resolve_static_asset(
    route_path: str, *, asset_prefix: str = DEFAULT_ASSET_PREFIX
) -> tuple[str, bytes] | None:
    """Resolve an allowlisted static asset route to ``(content_type, bytes)``.

    Any path not explicitly present in :data:`STATIC_ASSET_ROUTES` (including
    directory traversal attempts such as ``..``) returns ``None``.
    """
    key = _match_route_key(route_path, asset_prefix=asset_prefix)
    if key is None:
        return None
    rel_path, content_type = STATIC_ASSET_ROUTES[key]
    root_resolved = STATIC_ROOT.resolve()
    target = (STATIC_ROOT / rel_path).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        logger.warning("Blocked static asset escape attempt: %s", route_path)
        return None
    if not target.is_file():
        logger.warning("Registered static asset missing on disk: %s", target)
        return None
    return content_type, target.read_bytes()


def read_board_template() -> str:
    """Read the packaged board HTML shell template."""
    return BOARD_TEMPLATE_PATH.read_text(encoding="utf-8")


def board_template_mtime_ns() -> int:
    """Return modification timestamp (ns) of the board HTML shell template."""
    try:
        return BOARD_TEMPLATE_PATH.stat().st_mtime_ns
    except OSError as exc:
        logger.debug("Board template stat failed: %s", exc)
        return 0


def registered_static_relpaths() -> tuple[str, ...]:
    """Return sorted relative paths of all browser-served static assets."""
    return tuple(sorted(rel for rel, _ in STATIC_ASSET_ROUTES.values()))
