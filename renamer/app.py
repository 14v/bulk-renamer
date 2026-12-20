"""Главное окно приложения."""

from __future__ import annotations

import re
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import (
    INVALID_CHARS_RE,
    RenameItem,
    apply_case,
    diff_segments,
    diff_sides,
    extract_date_from_name,
    file_creation_time,
    format_date_prefix,
    join_date_and_name,
    parse_extensions,
    perform_two_phase_rename,
)
from .preview_table import PreviewTable


# Пресеты поиска и замены: название -> (найти, заменить на, regex)
REPLACE_PRESETS: dict[str, tuple[str, str, bool]] = {
    "Без пробелов": (" ", "_", False),
}


# Режимы блока «Дата»: значение -> подпись
DATE_MODES = (
    ("none", "Не менять"),
    ("created", "Добавить дату создания файла"),
    ("from_name", "Перенести дату из имени в начало"),
)


# Колонки предпросмотра: (ключ, заголовок, ширина в символах, растягивать)
LINES_VIEW_COLUMNS = (
    ("selected", "✓", 3, False),
    ("name", "Текущее / новое имя", 60, True),
    ("status", "Статус", 20, False),
)
COLUMNS_VIEW_COLUMNS = (
    ("selected", "✓", 3, False),
    ("old_name", "Текущее имя", 34, True),
    ("new_name", "Новое имя", 34, True),
    ("status", "Статус", 20, False),
)


class BulkRenamerApp(tk.Tk):
    def __init__(self, initial_folder: Path | None = None) -> None:
        super().__init__()
        self.title("Массовое переименование файлов")
        self.geometry("1080x880")
        self.minsize(900, 800)

        self.items: list[RenameItem] = []
        self.undo_history: list[list[tuple[Path, Path]]] = []

        self._setup_style()
        self._hide_hidden_files_in_dialogs()
        self._init_vars()
        self._build_ui()
        self._bind_traces()

        if initial_folder is not None:
            self.folder_var.set(str(initial_folder))
            self.after_idle(self._load_files)

    def _hide_hidden_files_in_dialogs(self) -> None:
        """Скрывает скрытые файлы и папки в диалоге выбора Tk (Linux/Unix).

        Вызов с неверным параметром заставляет Tk загрузить код диалога, чтобы
        появились его переменные. На Windows и macOS используются системные диалоги,
        там это ни на что не влияет.
        """
        try:
            self.tk.call("catch", "tk_getOpenFile -foobarbaz")
            self.tk.call("set", "::tk::dialog::file::showHiddenBtn", "1")
            self.tk.call("set", "::tk::dialog::file::showHiddenVar", "0")
        except tk.TclError:
            pass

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

        self.view_mode_var = tk.StringVar(value="lines")
        self.date_mode_var = tk.StringVar(value="none")
        self.date_with_time_var = tk.BooleanVar(value=True)

        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.regex_var = tk.BooleanVar(value=False)
        self.case_sensitive_var = tk.BooleanVar(value=False)
        self.preset_vars = {name: tk.BooleanVar(value=False) for name in REPLACE_PRESETS}
        self.custom_replace_var = tk.BooleanVar(value=False)

        self.prefix_var = tk.StringVar()
        self.suffix_var = tk.StringVar()

        self.numbering_var = tk.BooleanVar(value=False)
        self.num_start_var = tk.IntVar(value=1)
        self.num_step_var = tk.IntVar(value=1)
        self.num_pad_var = tk.IntVar(value=3)
        self.num_pos_var = tk.StringVar(value="end")

        self.case_mode_var = tk.StringVar(value="lower")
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
        main_pane.add(rules_container, weight=0)
        main_pane.add(preview_container, weight=1)

        self._build_rules_panel(rules_container)
        self._build_preview_panel(preview_container)

        # 3. Нижняя панель действий
        bottom_frame = ttk.Frame(root_frame, padding=(0, 10, 0, 0))
        bottom_frame.pack(side=tk.BOTTOM, fill=tk.X, before=main_pane)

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
        # Дата
        date_box = ttk.LabelFrame(parent, text="Дата", padding=8)
        date_box.pack(fill=tk.X, pady=(0, 8))
        for value, label in DATE_MODES:
            ttk.Radiobutton(date_box, text=label, value=value, variable=self.date_mode_var).pack(anchor=tk.W)
        time_row = ttk.Frame(date_box)
        time_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Checkbutton(time_row, text="Со временем", variable=self.date_with_time_var).pack(side=tk.LEFT)
        ttk.Label(time_row, text="2026-12-31_12-59_имя", style="Hint.TLabel").pack(side=tk.RIGHT)

        # Поиск и замена
        replace_box = ttk.LabelFrame(parent, text="Поиск и замена", padding=8)
        replace_box.pack(fill=tk.X, pady=(0, 8))

        row = 0
        for name, var in self.preset_vars.items():
            ttk.Checkbutton(replace_box, text=name, variable=var).grid(row=row, column=0, columnspan=2, sticky=tk.W)
            row += 1

        ttk.Checkbutton(
            replace_box,
            text="Текст",
            variable=self.custom_replace_var,
            command=self._update_custom_replace_state,
        ).grid(row=row, column=0, columnspan=2, sticky=tk.W)
        row += 1

        self.custom_replace_widgets: list[ttk.Widget] = []
        find_label = ttk.Label(replace_box, text="Найти:")
        find_label.grid(row=row, column=0, sticky=tk.W, padx=(20, 0))
        find_entry = ttk.Entry(replace_box, textvariable=self.find_var)
        find_entry.grid(row=row, column=1, sticky=tk.EW, padx=(6, 0), pady=2)
        row += 1

        replace_label = ttk.Label(replace_box, text="Заменить на:")
        replace_label.grid(row=row, column=0, sticky=tk.W, padx=(20, 0))
        replace_entry = ttk.Entry(replace_box, textvariable=self.replace_var)
        replace_entry.grid(row=row, column=1, sticky=tk.EW, padx=(6, 0), pady=2)
        row += 1

        flags_row = ttk.Frame(replace_box)
        flags_row.grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=(20, 0), pady=(4, 0))
        regex_check = ttk.Checkbutton(flags_row, text="Regex", variable=self.regex_var)
        regex_check.pack(side=tk.LEFT, padx=(0, 12))
        case_check = ttk.Checkbutton(flags_row, text="Учитывать регистр", variable=self.case_sensitive_var)
        case_check.pack(side=tk.LEFT)

        self.custom_replace_widgets = [find_label, find_entry, replace_label, replace_entry, regex_check, case_check]
        self._update_custom_replace_state()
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

        view_row = ttk.Frame(parent)
        view_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(view_row, text="Вид:").pack(side=tk.LEFT, padx=(0, 6))
        for value, label in (("lines", "Построчно"), ("columns", "Колонки")):
            ttk.Radiobutton(
                view_row, text=label, value=value, variable=self.view_mode_var, command=self._switch_view
            ).pack(side=tk.LEFT, padx=(0, 12))

        self.tables = {
            "lines": PreviewTable(
                parent, LINES_VIEW_COLUMNS, on_row_click=self._toggle_item, line_spacing=1, row_gap=8
            ),
            "columns": PreviewTable(parent, COLUMNS_VIEW_COLUMNS, on_row_click=self._toggle_item),
        }
        self.table = self.tables[self.view_mode_var.get()]
        self.table.pack(fill=tk.BOTH, expand=True)

    def _switch_view(self) -> None:
        new_table = self.tables[self.view_mode_var.get()]
        if new_table is self.table:
            return
        self.table.pack_forget()
        self.table = new_table
        self.table.pack(fill=tk.BOTH, expand=True)
        self._refresh_tree()

    def _bind_traces(self) -> None:
        vars_to_watch = (
            self.date_mode_var,
            self.date_with_time_var,
            self.find_var,
            self.replace_var,
            self.regex_var,
            self.case_sensitive_var,
            self.custom_replace_var,
            *self.preset_vars.values(),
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

    def _update_custom_replace_state(self) -> None:
        state = "!disabled" if self.custom_replace_var.get() else "disabled"
        for widget in self.custom_replace_widgets:
            widget.state([state])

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
                created=file_creation_time(p),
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

        prefix = self.prefix_var.get()
        suffix = self.suffix_var.get()
        use_num = self.numbering_var.get()
        num_start = self._safe_int(self.num_start_var, 1)
        num_step = max(1, self._safe_int(self.num_step_var, 1))
        num_pad = max(1, self._safe_int(self.num_pad_var, 3))
        num_pos = self.num_pos_var.get()
        case_mode = self.case_mode_var.get()
        new_ext_raw = self.new_ext_var.get().strip()
        date_mode = self.date_mode_var.get()
        date_with_time = self.date_with_time_var.get()

        # Правила замены: отмеченные пресеты, затем custom
        regex_error: str | None = None
        replace_rules: list[tuple[re.Pattern[str], str]] = []
        for name, var in self.preset_vars.items():
            if var.get():
                find_text, replace_text, use_regex = REPLACE_PRESETS[name]
                replace_rules.append((re.compile(find_text if use_regex else re.escape(find_text)), replace_text))

        find_text = self.find_var.get()
        if self.custom_replace_var.get() and find_text:
            flags = 0 if self.case_sensitive_var.get() else re.IGNORECASE
            if self.regex_var.get():
                try:
                    replace_rules.append((re.compile(find_text, flags), self.replace_var.get()))
                except re.error as exc:
                    regex_error = f"Ошибка Regex: {exc}"
            else:
                replace_rules.append((re.compile(re.escape(find_text), flags), self.replace_var.get()))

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

            # Дата: определяем до остальных правил, ставим в самое начало в конце
            date_prefix = ""
            if date_mode == "created" and item.created is not None:
                date_prefix = format_date_prefix(item.created, date_with_time)
                # Не добавляем дату повторно, если имя уже с неё начинается
                if stem == date_prefix:
                    stem = ""
                elif stem.startswith(f"{date_prefix}_"):
                    stem = stem[len(date_prefix) + 1:]
            elif date_mode == "from_name":
                found = extract_date_from_name(stem)
                if found is not None:
                    moment, has_time, stem = found
                    date_prefix = format_date_prefix(moment, date_with_time and has_time)

            if regex_error is None:
                for pattern, replace_text in replace_rules:
                    try:
                        stem = pattern.sub(replace_text, stem)
                    except re.error as exc:
                        regex_error = f"Ошибка замены: {exc}"
                        break

            stem = apply_case(stem, case_mode)
            stem = f"{prefix}{stem}{suffix}"

            if use_num:
                num_str = str(counter).zfill(num_pad)
                counter += num_step
                stem = f"{num_str}_{stem}" if num_pos == "start" else f"{stem}_{num_str}"

            if date_prefix:
                stem = join_date_and_name(date_prefix, stem)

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
        lines_view = self.view_mode_var.get() == "lines"
        rows: list[dict[str, list[list[tuple[str, str]]]]] = []
        row_tags: list[str] = []
        for item in self.items:
            mark = "✓" if item.selected else " "
            old_name = item.source_path.name
            changed = item.selected and item.new_name != old_name
            row: dict[str, list[list[tuple[str, str]]]] = {
                "selected": [[(mark, "same")]],
                "status": [[(item.status, "same")]],
            }
            if lines_view:
                folder = item.rel_display[: len(item.rel_display) - len(old_name)]
                if changed:
                    _old_parts, new_parts = diff_sides(old_name, item.new_name)
                    row["name"] = [[(item.rel_display, "same")], [(folder, "same")] + new_parts]
                else:
                    row["name"] = [[(item.rel_display, "same")]]
            else:
                new_parts = diff_segments(old_name, item.new_name) if changed else [(item.new_name, "same")]
                row["old_name"] = [[(item.rel_display, "same")]]
                row["new_name"] = [new_parts]
            rows.append(row)
            row_tags.append(item.tag)
        self.table.set_rows(rows, row_tags)

    def _reset_rules(self) -> None:
        self.find_var.set("")
        self.replace_var.set("")
        self.regex_var.set(False)
        self.case_sensitive_var.set(False)
        for var in self.preset_vars.values():
            var.set(False)
        self.custom_replace_var.set(False)
        self._update_custom_replace_state()
        self.prefix_var.set("")
        self.suffix_var.set("")
        self.numbering_var.set(False)
        self.num_start_var.set(1)
        self.num_step_var.set(1)
        self.num_pad_var.set(3)
        self.num_pos_var.set("end")
        self.case_mode_var.set("lower")
        self.new_ext_var.set("")
        self.date_mode_var.set("none")
        self.date_with_time_var.set(True)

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
            reverse_pairs = perform_two_phase_rename(to_rename)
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
            perform_two_phase_rename(last_batch)
        except OSError as exc:
            messagebox.showerror("Ошибка отмены", f"Не удалось отменить переименование:\n{exc}")
            return

        self.undo_history.pop()
        if not self.undo_history:
            self.undo_btn.configure(state=tk.DISABLED)

        messagebox.showinfo("Отменено", "Прежние имена файлов восстановлены.")
        self._load_files()
