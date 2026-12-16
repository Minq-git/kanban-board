"""Standalone CLI for running the git-backed Kanban board on any repository."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from kanban_board.common import relative_display_path
from kanban_board.http import is_loopback_host, serve_board
from kanban_board.hygiene import run_hygiene_cli
from kanban_board.store import BoardConfig, detect_git_root, RoadmapStore

logger = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kanban-board",
        description=(
            "Serve a local, git-backed visual Kanban roadmap & bug tracker "
            "stored inside the current repository."
        ),
    )
    parser.add_argument(
        "--file",
        default="docs/roadmap.json",
        help=(
            "Path to the project-local roadmap JSON file (default: %(default)s)"
        ),
    )
    parser.add_argument(
        "--project",
        default="",
        help="Display name for the project (defaults to repo folder name)",
    )
    parser.add_argument(
        "--prefix",
        default="TASK",
        help="Card ID prefix for non-bug items (default: %(default)s)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP bind host (default: %(default)s)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8787,
        help="HTTP listening port (default: %(default)s)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the board automatically in your web browser",
    )
    parser.add_argument(
        "--auth-token",
        default=None,
        help=(
            "Explicit auth token (required when --host is non-loopback; "
            "defaults to KANBAN_AUTH_TOKEN env var)"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and run either the hygiene gate or board server."""
    raw_args = sys.argv[1:] if argv is None else list(argv)
    if raw_args and raw_args[0] == "check":
        return run_hygiene_cli(raw_args[1:])
    args = _build_parser().parse_args(raw_args)
    auth_token = (
        args.auth_token
        if args.auth_token is not None
        else os.environ.get("KANBAN_AUTH_TOKEN", "")
    ).strip() or None
    if not is_loopback_host(args.host) and not auth_token:
        print(
            f"Error: refusing to bind non-loopback host '{args.host}' without "
            "--auth-token (or KANBAN_AUTH_TOKEN). Prefer --host 127.0.0.1 with "
            "SSH port-forwarding.",
            file=sys.stderr,
        )
        return 2

    board_path = Path(args.file)
    git_root = detect_git_root(board_path)
    project_name = args.project.strip() or git_root.name or "Project Roadmap"
    data_label = relative_display_path(board_path, git_root)

    cfg = BoardConfig(
        project=project_name,
        item_prefix=args.prefix,
        data_label=data_label,
    )
    store = RoadmapStore(path=board_path, root=git_root, config=cfg)
    server = serve_board(
        store,
        host=args.host,
        port=args.port,
        open_browser=args.open,
        auth_token=auth_token,
    )
    print(
        f"Kanban board for '{project_name}' running at "
        f"http://{args.host}:{args.port}/ (data: {board_path})"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.debug("Kanban board server interrupted by user")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
