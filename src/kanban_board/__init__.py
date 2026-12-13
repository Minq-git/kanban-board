"""Standalone, zero-dependency git-backed Kanban roadmap & bug tracker.

Designed to be extracted into its own repository and reused across any project
while keeping each project's tasks inside that project's own JSON file.
"""

from __future__ import annotations

from kanban_board.http import KanbanRouter, render_board_html, serve_board
from kanban_board.hygiene import (
    check_board_integrity,
    check_ci_range,
    check_commit_message,
    extract_card_ids,
    is_exempt_commit_message,
    is_implementation_path,
    load_roadmap_items,
    run_hygiene_cli,
)
from kanban_board.store import (
    BoardConfig,
    DEFAULT_CATEGORIES,
    DEFAULT_COLUMNS,
    DEFAULT_PHASES,
    DEFAULT_TYPE_DEFS,
    detect_git_contributor,
    detect_repo_url,
    list_git_contributors,
    list_recent_commits,
    PROTECTED_TYPE_IDS,
    RoadmapStore,
    sanitize_hex_color,
    VALID_PRIORITIES,
    VALID_STATUSES,
    VALID_TYPES,
)

__all__ = [
    "DEFAULT_CATEGORIES",
    "DEFAULT_COLUMNS",
    "DEFAULT_PHASES",
    "DEFAULT_TYPE_DEFS",
    "PROTECTED_TYPE_IDS",
    "VALID_PRIORITIES",
    "VALID_STATUSES",
    "VALID_TYPES",
    "BoardConfig",
    "KanbanRouter",
    "RoadmapStore",
    "check_board_integrity",
    "check_ci_range",
    "check_commit_message",
    "detect_git_contributor",
    "detect_repo_url",
    "extract_card_ids",
    "is_exempt_commit_message",
    "is_implementation_path",
    "list_git_contributors",
    "list_recent_commits",
    "load_roadmap_items",
    "render_board_html",
    "run_hygiene_cli",
    "sanitize_hex_color",
    "serve_board",
]
