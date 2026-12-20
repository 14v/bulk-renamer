"""Логика переименования без GUI: правила, проверки, сравнение имён, переименование на диске."""

from __future__ import annotations

import difflib
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path


INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class RenameItem:
    source_path: Path
    rel_display: str
    new_name: str
    selected: bool = True
    status: str = "Без изменений"
    tag: str = "unchanged"


def apply_case(text: str, mode: str) -> str:
    if mode == "lower":
        return text.lower()
    if mode == "upper":
        return text.upper()
    if mode == "title":
        return text.title()
    if mode == "capitalize":
        return text.capitalize()
    return text


def parse_extensions(ext_filter: str) -> set[str]:
    raw = ext_filter.strip()
    if not raw or raw == "*":
        return set()
    result: set[str] = set()
    for part in re.split(r"[,;\s]+", raw):
        cleaned = part.strip().lstrip("*").lower()
        if not cleaned:
            continue
        if not cleaned.startswith("."):
            cleaned = f".{cleaned}"
        result.add(cleaned)
    return result


def diff_segments(old: str, new: str) -> list[tuple[str, str]]:
    """Разбивает новое имя на части: same / added / removed (удалённые пробелы не показываются)."""
    segments: list[tuple[str, str]] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            segments.append((new[j1:j2], "same"))
            continue
        removed = "".join(ch for ch in old[i1:i2] if not ch.isspace())
        if removed:
            segments.append((removed, "removed"))
        if j2 > j1:
            segments.append((new[j1:j2], "added"))
    return segments


def perform_two_phase_rename(pairs: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """Безопасное переименование через временные имена для избежания коллизий."""
    temp_pairs: list[tuple[Path, Path, Path]] = []
    completed_reverse: list[tuple[Path, Path]] = []

    try:
        for src, dst in pairs:
            temp_path = src.with_name(f".__rename_tmp_{uuid.uuid4().hex}_{src.name}")
            os.replace(src, temp_path)
            temp_pairs.append((src, temp_path, dst))

        for src, temp_path, dst in temp_pairs:
            os.replace(temp_path, dst)
            completed_reverse.append((dst, src))
    except OSError as exc:
        # Пытаемся откатить временные файлы обратно при ошибке
        for orig_src, temp_path, _dst in temp_pairs:
            if temp_path.exists() and not orig_src.exists():
                try:
                    os.replace(temp_path, orig_src)
                except OSError:
                    pass
        raise exc

    return completed_reverse
