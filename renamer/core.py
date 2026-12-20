"""Логика переименования без GUI: правила, проверки, сравнение имён, переименование на диске."""

from __future__ import annotations

import difflib
import os
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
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
    created: datetime | None = None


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


def _diff_key(ch: str) -> str:
    """Символ для сравнения: без учёта регистра, пробел и «_» считаются одинаковыми."""
    if ch.isspace():
        return "_"
    lowered = ch.lower()
    return lowered if len(lowered) == 1 else ch


def diff_segments(old: str, new: str) -> list[tuple[str, str]]:
    """Разбивает новое имя на части: same / modified / added / removed.

    modified — изменились только регистр или пробел ↔ «_»; удалённые пробелы не показываются.
    """
    segments: list[tuple[str, str]] = []

    def push(text: str, tag: str) -> None:
        if not text:
            return
        if segments and segments[-1][1] == tag:
            segments[-1] = (segments[-1][0] + text, tag)
        else:
            segments.append((text, tag))

    old_keys = [_diff_key(ch) for ch in old]
    new_keys = [_diff_key(ch) for ch in new]
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for old_ch, new_ch in zip(old[i1:i2], new[j1:j2]):
                push(new_ch, "same" if old_ch == new_ch else "modified")
            continue
        push("".join(ch for ch in old[i1:i2] if not ch.isspace()), "removed")
        push(new[j1:j2], "added")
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



def diff_sides(old: str, new: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Подсветка для построчного режима: (части старого имени, части нового имени).

    Старое: same / modified / removed. Новое: same / modified / added.
    """
    old_segments: list[tuple[str, str]] = []
    new_segments: list[tuple[str, str]] = []

    def push(segments: list[tuple[str, str]], text: str, tag: str) -> None:
        if not text:
            return
        if segments and segments[-1][1] == tag:
            segments[-1] = (segments[-1][0] + text, tag)
        else:
            segments.append((text, tag))

    old_keys = [_diff_key(ch) for ch in old]
    new_keys = [_diff_key(ch) for ch in new]
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for old_ch, new_ch in zip(old[i1:i2], new[j1:j2]):
                tag = "same" if old_ch == new_ch else "modified"
                push(old_segments, old_ch, tag)
                push(new_segments, new_ch, tag)
            continue
        push(old_segments, old[i1:i2], "removed")
        push(new_segments, new[j1:j2], "added")
    return old_segments, new_segments

# --- Даты ---------------------------------------------------------------

_Y = r"(?:19|20)\d\d"
_M = r"0[1-9]|1[0-2]"
_D = r"0[1-9]|[12]\d|3[01]"
# Время после даты: " at 12.59.03", " в 12.59", "_12-59", "T12:59:03", " 12 59"
_TIME = (
    r"(?:(?:\s+(?:at|в)\s+|[ _T-])"
    r"(?P<H>[01]?\d|2[0-3])[.:_ -]?(?P<Mi>[0-5]\d)(?:[.:_ -]?(?P<S>[0-5]\d))?)?"
)
DATE_PATTERNS = (
    # 2026-12-31, 2026.12.31, 2026_12_31, 2026 12 31
    re.compile(rf"(?<!\d)(?P<y>{_Y})(?P<sep>[-_. ])(?P<m>{_M})(?P=sep)(?P<d>{_D}){_TIME}(?!\d)", re.IGNORECASE),
    # 31.12.2026, 31-12-2026, 31 12 2026
    re.compile(rf"(?<!\d)(?P<d>{_D})(?P<sep>[-_. ])(?P<m>{_M})(?P=sep)(?P<y>{_Y}){_TIME}(?!\d)", re.IGNORECASE),
    # 20261231, 20261231_125903
    re.compile(rf"(?<!\d)(?P<y>{_Y})(?P<m>{_M})(?P<d>{_D}){_TIME}(?!\d)", re.IGNORECASE),
)
_EDGE_SEPARATORS = " _-."


def file_creation_time(path: Path) -> datetime | None:
    """Дата создания файла; где ОС её не даёт (обычно Linux) — дата изменения."""
    try:
        st = path.stat()
    except OSError:
        return None
    birth = getattr(st, "st_birthtime", None)
    if birth is None:
        birth = st.st_ctime if sys.platform == "win32" else st.st_mtime
    return datetime.fromtimestamp(birth)


def format_date_prefix(moment: datetime, with_time: bool) -> str:
    return moment.strftime("%Y-%m-%d_%H-%M" if with_time else "%Y-%m-%d")


def extract_date_from_name(stem: str) -> tuple[datetime, bool, str] | None:
    """Ищет дату в имени (берётся последняя найденная).

    Возвращает (дата, найдено ли время, имя без даты) или None.
    """
    best: re.Match[str] | None = None
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(stem):
            if best is None or match.start() > best.start():
                best = match
    if best is None:
        return None

    has_time = best.group("H") is not None
    try:
        moment = datetime(
            int(best.group("y")),
            int(best.group("m")),
            int(best.group("d")),
            int(best.group("H") or 0),
            int(best.group("Mi") or 0),
        )
    except ValueError:  # например, 31 февраля
        return None

    left = stem[: best.start()].rstrip(_EDGE_SEPARATORS)
    right = stem[best.end():].lstrip(_EDGE_SEPARATORS)
    rest = f"{left} {right}" if left and right else left or right
    return moment, has_time, rest.strip(_EDGE_SEPARATORS)


def join_date_and_name(date_prefix: str, name: str) -> str:
    return f"{date_prefix}_{name}" if name else date_prefix
