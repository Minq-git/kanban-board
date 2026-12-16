"""Explicit allowlisted static-asset registry for ``kanban_board``.

Separates packaged frontend asset resolution from HTTP routing so that no
request path can traverse outside ``src/kanban_board/static/`` and every
browser-served asset is explicitly registered and synchronized with package
metadata.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

STATIC_ROOT = Path(__file__).with_name("static")
BOARD_TEMPLATE_PATH = STATIC_ROOT / "board" / "index.html"
DEFAULT_FAVICON_LINK = (
    '<link rel="icon" type="image/svg+xml" href="/favicon.svg" />'
)

# Explicit URL route -> (relative path under static/, Content-Type).
STATIC_ASSET_ROUTES: dict[str, tuple[str, str]] = {
    "/favicon.svg": (
        "shared/favicon.svg",
        "image/svg+xml; charset=utf-8",
    ),
    "/static/shared/shared.css": (
        "shared/shared.css",
        "text/css; charset=utf-8",
    ),
    "/static/shared/shared.js": (
        "shared/shared.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board.css": (
        "board/board.css",
        "text/css; charset=utf-8",
    ),
    "/static/board/board-data.json": (
        "board/board-data.json",
        "application/json; charset=utf-8",
    ),
    "/static/board/board-state.js": (
        "board/board-state.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board-markdown.js": (
        "board/board-markdown.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board-render.js": (
        "board/board-render.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board-modal.js": (
        "board/board-modal.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board-taxonomy.js": (
        "board/board-taxonomy.js",
        "text/javascript; charset=utf-8",
    ),
    "/static/board/board.js": (
        "board/board.js",
        "text/javascript; charset=utf-8",
    ),
}


def resolve_static_asset(route_path: str) -> tuple[str, bytes] | None:
    """Resolve an allowlisted static asset route to ``(content_type, bytes)``.

    Any path not explicitly present in :data:`STATIC_ASSET_ROUTES` (including
    directory traversal attempts such as ``..``) returns ``None``.
    """
    entry = STATIC_ASSET_ROUTES.get(route_path)
    if entry is None:
        return None
    rel_path, content_type = entry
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
