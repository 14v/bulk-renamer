#!/usr/bin/env python3
"""
Кроссплатформенное GUI-приложение для массового переименования файлов.
Работает на Windows, macOS и Linux (использует только стандартную библиотеку Python).
"""

from __future__ import annotations

import difflib
import os
import re
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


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


class PreviewTable(ttk.Frame):
    """Таблица предпросмотра с цветовой подсветкой частей текста (на основе синхронных tk.Text)."""

    # ключ, заголовок, ширина в символах, растягивать
    COLUMNS = (
        ("selected", "✓", 3, False),
        ("old_name", "Текущее имя", 34, True),
        ("new_name", "Новое имя", 34, True),
        ("status", "Статус", 20, False),
    )

    def __init__(self, parent: tk.Misc, on_row_click) -> None:
        super().__init__(parent)
        self._on_row_click = on_row_click
        self._row_count = 0
        self.texts: dict[str, tk.Text] = {}

        style = ttk.Style(self)
        style.configure("PreviewHeading.TLabel", padding=(6, 4), relief=tk.RIDGE)

        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.grid(row=0, column=0, sticky=tk.NSEW)

        self.y_scroll = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._yview)
        self.y_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        for key, title, width, stretch in self.COLUMNS:
            col = ttk.Frame(pane)
            anchor = tk.CENTER if key == "selected" else tk.W
            ttk.Label(col, text=title, anchor=anchor, style="PreviewHeading.TLabel").pack(fill=tk.X)
            text = tk.Text(
                col,
                width=width,
                height=1,
                wrap=tk.NONE,
                font="TkDefaultFont",
                background="#ffffff",
                borderwidth=0,
                highlightthickness=0,
                padx=6,
                spacing1=4,
                spacing3=4,
                cursor="arrow",
                takefocus=0,
                exportselection=False,
                yscrollcommand=self._on_text_scroll,
            )
            text.pack(fill=tk.BOTH, expand=True)
            if key == "selected":
                text.tag_configure("center", justify=tk.CENTER)

            # Цвета строк (ниже по приоритету)
            text.tag_configure("changed", foreground="#202020")
            text.tag_configure("unchanged", foreground="#666666")
            text.tag_configure("conflict", foreground="#b00020", background="#fdecea")
            # Подсветка частей имени (выше по приоритету)
            text.tag_configure("added", foreground="#1b5e20", background="#c8f2c2")
            text.tag_configure("removed", foreground="#b00020", background="#f8d0d0", overstrike=True)

            for seq in ("<Button-1>", "<B1-Motion>", "<Double-Button-1>", "<Triple-Button-1>"):
                text.bind(seq, lambda _e: "break")
            text.bind("<ButtonRelease-1>", lambda e, t=text: self._handle_click(t, e))

            text.configure(state=tk.DISABLED)
            self.texts[key] = text
            pane.add(col, weight=1 if stretch else 0)

    def _yview(self, *args) -> None:
        for text in self.texts.values():
            text.yview(*args)

    def _on_text_scroll(self, first: str, last: str) -> None:
        self.y_scroll.set(first, last)
        target = float(first)
        for text in self.texts.values():
            if abs(text.yview()[0] - target) > 1e-9:
                text.yview_moveto(target)

    def _handle_click(self, text: tk.Text, event: tk.Event) -> str:
        line = int(text.index(f"@{event.x},{event.y}").split(".")[0])
        bbox = text.dlineinfo(f"{line}.0")
        if bbox is not None and bbox[1] <= event.y < bbox[1] + bbox[3] and 1 <= line <= self._row_count:
            self._on_row_click(line - 1)
        return "break"

    def set_rows(self, rows: list[dict[str, list[tuple[str, str]]]], row_tags: list[str]) -> None:
        """rows: для каждой строки словарь колонка -> список (текст, тег части)."""
        first_visible = self.texts["old_name"].yview()[0]
        self._row_count = len(rows)
        for key, text in self.texts.items():
            extra = ("center",) if key == "selected" else ()
            args: list = []
            for row, row_tag in zip(rows, row_tags):
                for chunk, part_tag in row[key]:
                    args.extend((chunk, (row_tag, part_tag) + extra))
                args.extend(("\n", (row_tag,) + extra))
            text.configure(state=tk.NORMAL)
            text.delete("1.0", tk.END)
            if args:
                text.insert(tk.END, *args)
            text.configure(state=tk.DISABLED)
            text.yview_moveto(first_visible)


class BulkRenamerApp(tk.Tk):
    def __init__(self, initial_folder: Path | None = None) -> None:
        super().__init__()
        self.title("Массовое переименование файлов")
        self.geometry("1080x700")
        self.minsize(900, 580)

        self.items: list[RenameItem] = []
        self.undo_history: list[list[tuple[Path, Path]]] = []

        self._setup_style()
        self._init_vars()
        self._build_ui()
        self._bind_traces()

        if initial_folder is not None:
            self.folder_var.set(str(initial_folder))
            self.after_idle(self._load_files)

    def _setup_style(self) -> None:
        style = ttk.Style(self)
        preferred_themes = ("vista", "aqua", "clam", "default")
        available = style.theme_names()
        for theme in preferred_themes:
            if theme in available:
                style.theme_use(theme)
                break

        style.configure("Title.TLabel", font=("Segoe UI", 11, "bold") if sys.platform == "win32" else ("Helvetica", 12, "bold"))
        style.configure("Hint.TLabel", foreground="#555555")
        style.configure("Accent.TButton", padding=(12, 6))
        style.configure("Treeview", rowheight=26)

    def _init_vars(self) -> None:
        self.folder_var = tk.StringVar()
        self.recursive_var = tk.BooleanVar(value=False)
        self.ext_filter_var = tk.StringVar(value="*")

        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.regex_var = tk.BooleanVar(value=False)
        self.case_sensitive_var = tk.BooleanVar(value=False)

        self.prefix_var = tk.StringVar()
        self.suffix_var = tk.StringVar()

        self.numbering_var = tk.BooleanVar(value=False)
        self.num_start_var = tk.IntVar(value=1)
        self.num_step_var = tk.IntVar(value=1)
        self.num_pad_var = tk.IntVar(value=3)
        self.num_pos_var = tk.StringVar(value="end")

        self.case_mode_var = tk.StringVar(value="none")
        self.new_ext_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Выберите папку с файлами для начала работы.")

    def _build_ui(self) -> None:
        root_frame = ttk.Frame(self, padding=12)
        root_frame.pack(fill=tk.BOTH, expand=True)

        # 1. Панель выбора папки
        folder_frame = ttk.LabelFrame(root_frame, text="1. Источник файлов", padding=10)
        folder_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(folder_frame, text="Папка:").grid(row=0, column=0, sticky=tk.W, padx=(0, 6))
        folder_entry = ttk.Entry(folder_frame, textvariable=self.folder_var)
        folder_entry.grid(row=0, column=1, sticky=tk.EW, padx=(0, 6))
        ttk.Button(folder_frame, text="Обзор...", command=self._choose_folder).grid(row=0, column=2, padx=(0, 6))
        ttk.Button(folder_frame, text="Обновить", command=self._load_files).grid(row=0, column=3)

        options_row = ttk.Frame(folder_frame)
        options_row.grid(row=1, column=0, columnspan=4, sticky=tk.EW, pady=(8, 0))
        ttk.Checkbutton(
            options_row,
            text="Включать подпапки",
            variable=self.recursive_var,
            command=self._load_files,
        ).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(options_row, text="Фильтр расширений (например: jpg, png или *):").pack(side=tk.LEFT, padx=(0, 6))
        ext_entry = ttk.Entry(options_row, textvariable=self.ext_filter_var, width=22)
        ext_entry.pack(side=tk.LEFT)
        ext_entry.bind("<Return>", lambda _e: self._load_files())
        ttk.Button(options_row, text="Применить фильтр", command=self._load_files).pack(side=tk.LEFT, padx=(6, 0))

        folder_frame.columnconfigure(1, weight=1)

        # 2. Основная область: правила слева, предпросмотр справа
        main_pane = ttk.PanedWindow(root_frame, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True)

        rules_container = ttk.Frame(main_pane, padding=(0, 0, 8, 0))
        preview_container = ttk.Frame(main_pane, padding=(8, 0, 0, 0))
        main_pane.add(rules_container, weight=1)
        main_pane.add(preview_container, weight=3)

        self._build_rules_panel(rules_container)
        self._build_preview_panel(preview_container)

        # 3. Нижняя панель действий
        bottom_frame = ttk.Frame(root_frame, padding=(0, 10, 0, 0))
        bottom_frame.pack(fill=tk.X)

        ttk.Label(bottom_frame, textvariable=self.status_var, style="Hint.TLabel").pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.undo_btn = ttk.Button(bottom_frame, text="Отменить последнее", command=self._undo_last, state=tk.DISABLED)
        self.undo_btn.pack(side=tk.RIGHT, padx=(6, 0))

        ttk.Button(bottom_frame, text="Сбросить правила", command=self._reset_rules).pack(side=tk.RIGHT, padx=(6, 0))
        self.rename_btn = ttk.Button(
            bottom_frame,
            text="Переименовать выбранные",
            style="Accent.TButton",
            command=self._execute_rename,
        )
        self.rename_btn.pack(side=tk.RIGHT)

    def _build_rules_panel(self, parent: ttk.Frame) -> None:
        # Поиск и замена
        replace_box = ttk.LabelFrame(parent, text="Поиск и замена", padding=8)
        replace_box.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(replace_box, text="Найти:").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(replace_box, textvariable=self.find_var).grid(row=0, column=1, sticky=tk.EW, padx=(6, 0), pady=2)

        ttk.Label(replace_box, text="Заменить на:").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(replace_box, textvariable=self.replace_var).grid(row=1, column=1, sticky=tk.EW, padx=(6, 0), pady=2)

        flags_row = ttk.Frame(replace_box)
        flags_row.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(4, 0))
        ttk.Checkbutton(flags_row, text="Regex", variable=self.regex_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(flags_row, text="Учитывать регистр", variable=self.case_sensitive_var).pack(side=tk.LEFT)
        replace_box.columnconfigure(1, weight=1)

        # Префикс / Суффикс
        affix_box = ttk.LabelFrame(parent, text="Префикс и суффикс", padding=8)
        affix_box.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(affix_box, text="Префикс:").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(affix_box, textvariable=self.prefix_var).grid(row=0, column=1, sticky=tk.EW, padx=(6, 0), pady=2)

        ttk.Label(affix_box, text="Суффикс:").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(affix_box, textvariable=self.suffix_var).grid(row=1, column=1, sticky=tk.EW, padx=(6, 0), pady=2)
        affix_box.columnconfigure(1, weight=1)

        # Нумерация
        num_box = ttk.LabelFrame(parent, text="Нумерация", padding=8)
        num_box.pack(fill=tk.X, pady=(0, 8))

        ttk.Checkbutton(num_box, text="Включить нумерацию", variable=self.numbering_var).grid(
            row=0, column=0, columnspan=4, sticky=tk.W, pady=(0, 4)
        )

        ttk.Label(num_box, text="Старт:").grid(row=1, column=0, sticky=tk.W)
        ttk.Spinbox(num_box, from_=0, to=999999, textvariable=self.num_start_var, width=6).grid(
            row=1, column=1, sticky=tk.W, padx=(4, 10), pady=2
        )

        ttk.Label(num_box, text="Шаг:").grid(row=1, column=2, sticky=tk.W)
        ttk.Spinbox(num_box, from_=1, to=1000, textvariable=self.num_step_var, width=6).grid(
            row=1, column=3, sticky=tk.W, padx=(4, 0), pady=2
        )

        ttk.Label(num_box, text="Цифр:").grid(row=2, column=0, sticky=tk.W)
        ttk.Spinbox(num_box, from_=1, to=8, textvariable=self.num_pad_var, width=6).grid(
            row=2, column=1, sticky=tk.W, padx=(4, 10), pady=2
        )

        ttk.Label(num_box, text="Где:").grid(row=2, column=2, sticky=tk.W)
        pos_combo = ttk.Combobox(
            num_box,
            textvariable=self.num_pos_var,
            values=("end", "start"),
            state="readonly",
            width=7,
        )
        pos_combo.grid(row=2, column=3, sticky=tk.W, padx=(4, 0), pady=2)

        # Регистр и расширение
        extra_box = ttk.LabelFrame(parent, text="Регистр и расширение", padding=8)
        extra_box.pack(fill=tk.X)

        ttk.Label(extra_box, text="Регистр имени:").grid(row=0, column=0, sticky=tk.W)
        case_combo = ttk.Combobox(
            extra_box,
            textvariable=self.case_mode_var,
            values=("none", "lower", "upper", "title", "capitalize"),
            state="readonly",
        )
        case_combo.grid(row=0, column=1, sticky=tk.EW, padx=(6, 0), pady=2)

        ttk.Label(extra_box, text="Новое расширение:").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(extra_box, textvariable=self.new_ext_var).grid(row=1, column=1, sticky=tk.EW, padx=(6, 0), pady=2)
        ttk.Label(extra_box, text="(оставьте пустым, чтобы не менять)", style="Hint.TLabel").grid(
            row=2, column=0, columnspan=2, sticky=tk.W, pady=(2, 0)
        )
        extra_box.columnconfigure(1, weight=1)

    def _build_preview_panel(self, parent: ttk.Frame) -> None:
        header_row = ttk.Frame(parent)
        header_row.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(header_row, text="2. Предпросмотр (клик по строке переключает выбор)", style="Title.TLabel").pack(
            side=tk.LEFT
        )
        ttk.Button(header_row, text="Снять выбор", command=lambda: self._set_all_selected(False)).pack(side=tk.RIGHT)
        ttk.Button(header_row, text="Выбрать все", command=lambda: self._set_all_selected(True)).pack(
            side=tk.RIGHT, padx=(0, 6)
        )

        self.table = PreviewTable(parent, on_row_click=self._toggle_item)
        self.table.pack(fill=tk.BOTH, expand=True)

    def _bind_traces(self) -> None:
        vars_to_watch = (
            self.find_var,
            self.replace_var,
            self.regex_var,
            self.case_sensitive_var,
            self.prefix_var,
            self.suffix_var,
            self.numbering_var,
            self.num_start_var,
            self.num_step_var,
            self.num_pad_var,
            self.num_pos_var,
            self.case_mode_var,
            self.new_ext_var,
        )
        for var in vars_to_watch:
            var.trace_add("write", lambda *_args: self._recalculate_preview())

    def _choose_folder(self) -> None:
        initial = self.folder_var.get().strip() or str(Path.home())
        selected = filedialog.askdirectory(initialdir=initial, title="Выберите папку с файлами")
        if selected:
            self.folder_var.set(selected)
            self._load_files()

    def _load_files(self) -> None:
        folder_text = self.folder_var.get().strip()
        if not folder_text:
            return

        root_path = Path(folder_text)
        if not root_path.is_dir():
            messagebox.showerror("Ошибка", f"Папка не найдена:\n{folder_text}")
            return

        allowed_exts = parse_extensions(self.ext_filter_var.get())
        iterator = root_path.rglob("*") if self.recursive_var.get() else root_path.iterdir()

        found_files: list[Path] = []
        for path in iterator:
            if not path.is_file():
                continue
            if allowed_exts and path.suffix.lower() not in allowed_exts:
                continue
            found_files.append(path)

        found_files.sort(key=lambda p: str(p.relative_to(root_path)).lower())

        self.items = [
            RenameItem(
                source_path=p,
                rel_display=str(p.relative_to(root_path)),
                new_name=p.name,
                selected=True,
            )
            for p in found_files
        ]
        self._recalculate_preview()

    def _set_all_selected(self, value: bool) -> None:
        for item in self.items:
            item.selected = value
        self._recalculate_preview()

    def _toggle_item(self, idx: int) -> None:
        if 0 <= idx < len(self.items):
            self.items[idx].selected = not self.items[idx].selected
            self._recalculate_preview()

    def _safe_int(self, var: tk.IntVar, default: int) -> int:
        try:
            return int(var.get())
        except (tk.TclError, ValueError):
            return default

    def _recalculate_preview(self) -> None:
        if not self.items:
            self._refresh_tree()
            self.status_var.set("Файлы не найдены или папка не выбрана.")
            return

        find_text = self.find_var.get()
        replace_text = self.replace_var.get()
        use_regex = self.regex_var.get()
        case_sensitive = self.case_sensitive_var.get()
        prefix = self.prefix_var.get()
        suffix = self.suffix_var.get()
        use_num = self.numbering_var.get()
        num_start = self._safe_int(self.num_start_var, 1)
        num_step = max(1, self._safe_int(self.num_step_var, 1))
        num_pad = max(1, self._safe_int(self.num_pad_var, 3))
        num_pos = self.num_pos_var.get()
        case_mode = self.case_mode_var.get()
        new_ext_raw = self.new_ext_var.get().strip()

        regex_error: str | None = None
        compiled_pattern: re.Pattern[str] | None = None
        if find_text:
            flags = 0 if case_sensitive else re.IGNORECASE
            if use_regex:
                try:
                    compiled_pattern = re.compile(find_text, flags)
                except re.error as exc:
                    regex_error = f"Ошибка Regex: {exc}"
            else:
                compiled_pattern = re.compile(re.escape(find_text), flags)

        # Вычисляем новые имена
        counter = num_start
        target_counts: dict[Path, int] = {}
        selected_sources = {item.source_path for item in self.items if item.selected}

        for item in self.items:
            if not item.selected:
                item.new_name = item.source_path.name
                item.status = "Пропущен"
                item.tag = "unchanged"
                continue

            stem = item.source_path.stem
            ext = item.source_path.suffix

            if regex_error is None and compiled_pattern is not None:
                try:
                    stem = compiled_pattern.sub(replace_text, stem)
                except re.error as exc:
                    regex_error = f"Ошибка замены: {exc}"

            stem = apply_case(stem, case_mode)
            stem = f"{prefix}{stem}{suffix}"

            if use_num:
                num_str = str(counter).zfill(num_pad)
                counter += num_step
                stem = f"{num_str}_{stem}" if num_pos == "start" else f"{stem}_{num_str}"

            if new_ext_raw:
                cleaned_ext = new_ext_raw if new_ext_raw.startswith(".") else f".{new_ext_raw}"
            else:
                cleaned_ext = ext

            item.new_name = f"{stem}{cleaned_ext}"
            target_path = item.source_path.with_name(item.new_name)
            target_counts[target_path] = target_counts.get(target_path, 0) + 1

        # Проверяем конфликты и статусы
        changed_count = 0
        conflict_count = 0

        for item in self.items:
            if not item.selected:
                continue
            if regex_error:
                item.status = regex_error
                item.tag = "conflict"
                conflict_count += 1
                continue

            if not item.new_name or item.new_name in (".", ".."):
                item.status = "Пустое имя"
                item.tag = "conflict"
                conflict_count += 1
                continue

            if INVALID_CHARS_RE.search(item.new_name):
                item.status = "Недопустимые символы"
                item.tag = "conflict"
                conflict_count += 1
                continue

            target_path = item.source_path.with_name(item.new_name)
            if target_path == item.source_path:
                item.status = "Без изменений"
                item.tag = "unchanged"
                continue

            if target_counts.get(target_path, 0) > 1:
                item.status = "Дубликат имени"
                item.tag = "conflict"
                conflict_count += 1
                continue

            if target_path.exists() and target_path not in selected_sources:
                item.status = "Файл уже существует"
                item.tag = "conflict"
                conflict_count += 1
                continue

            item.status = "Будет переименован"
            item.tag = "changed"
            changed_count += 1

        self._refresh_tree()
        self.status_var.set(
            f"Всего: {len(self.items)} | К переименованию: {changed_count} | Конфликтов: {conflict_count}"
        )

    def _refresh_tree(self) -> None:
        rows: list[dict[str, list[tuple[str, str]]]] = []
        row_tags: list[str] = []
        for item in self.items:
            mark = "✓" if item.selected else " "
            old_name = item.source_path.name
            if item.selected and item.new_name != old_name:
                new_parts = diff_segments(old_name, item.new_name)
            else:
                new_parts = [(item.new_name, "same")]
            rows.append(
                {
                    "selected": [(mark, "same")],
                    "old_name": [(item.rel_display, "same")],
                    "new_name": new_parts,
                    "status": [(item.status, "same")],
                }
            )
            row_tags.append(item.tag)
        self.table.set_rows(rows, row_tags)

    def _reset_rules(self) -> None:
        self.find_var.set("")
        self.replace_var.set("")
        self.regex_var.set(False)
        self.case_sensitive_var.set(False)
        self.prefix_var.set("")
        self.suffix_var.set("")
        self.numbering_var.set(False)
        self.num_start_var.set(1)
        self.num_step_var.set(1)
        self.num_pad_var.set(3)
        self.num_pos_var.set("end")
        self.case_mode_var.set("none")
        self.new_ext_var.set("")

    def _perform_two_phase_rename(self, pairs: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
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

    def _execute_rename(self) -> None:
        conflicts = [item for item in self.items if item.selected and item.tag == "conflict"]
        if conflicts:
            messagebox.showwarning(
                "Обнаружены конфликты",
                f"Невозможно выполнить переименование: найдено конфликтов ({len(conflicts)}).\n"
                "Исправьте правила или снимите выделение с проблемных файлов.",
            )
            return

        to_rename = [
            (item.source_path, item.source_path.with_name(item.new_name))
            for item in self.items
            if item.selected and item.tag == "changed"
        ]
        if not to_rename:
            messagebox.showinfo("Нет изменений", "Нет выбранных файлов для переименования.")
            return

        if not messagebox.askyesno(
            "Подтверждение",
            f"Переименовать выбранные файлы ({len(to_rename)} шт.)?",
        ):
            return

        try:
            reverse_pairs = self._perform_two_phase_rename(to_rename)
        except OSError as exc:
            messagebox.showerror("Ошибка переименования", f"Не удалось переименовать файлы:\n{exc}")
            self._load_files()
            return

        self.undo_history.append(reverse_pairs)
        self.undo_btn.configure(state=tk.NORMAL)
        messagebox.showinfo("Готово", f"Успешно переименовано файлов: {len(to_rename)}.")
        self._load_files()

    def _undo_last(self) -> None:
        if not self.undo_history:
            return
        last_batch = self.undo_history[-1]
        if not messagebox.askyesno(
            "Отмена переименования",
            f"Вернуть прежние имена для {len(last_batch)} файлов?",
        ):
            return

        try:
            self._perform_two_phase_rename(last_batch)
        except OSError as exc:
            messagebox.showerror("Ошибка отмены", f"Не удалось отменить переименование:\n{exc}")
            return

        self.undo_history.pop()
        if not self.undo_history:
            self.undo_btn.configure(state=tk.DISABLED)

        messagebox.showinfo("Отменено", "Прежние имена файлов восстановлены.")
        self._load_files()


def main() -> None:
    app = BulkRenamerApp(initial_folder=resolve_initial_folder(sys.argv))
    app.mainloop()


if __name__ == "__main__":
    main()