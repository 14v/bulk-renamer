"""Определение начальной папки при запуске."""

from __future__ import annotations

import sys
from pathlib import Path


def started_from_console() -> bool:
    """Запущено ли приложение из терминала (а не через ярлык / файловый менеджер)."""
    for stream in (sys.stdin, sys.stdout):
        try:
            if stream is not None and stream.isatty():
                return True
        except (AttributeError, ValueError, OSError):
            continue
    return False


def resolve_initial_folder(argv: list[str]) -> Path | None:
    """Папка из аргумента командной строки, либо текущая папка при запуске из консоли."""
    if len(argv) > 1:
        candidate = Path(argv[1]).expanduser()
        if candidate.is_file():
            candidate = candidate.parent
        if candidate.is_dir():
            return candidate.resolve()
    if started_from_console():
        cwd = Path.cwd()
        if cwd.is_dir():
            return cwd
    return None
