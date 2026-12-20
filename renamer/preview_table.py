"""Таблица предпросмотра с подсветкой изменённых частей имён."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class PreviewTable(ttk.Frame):
    """Таблица предпросмотра с цветовой подсветкой частей текста (на основе синхронных tk.Text).

    Строка таблицы может занимать несколько строк текста (построчный режим).
    """

    def __init__(
        self,
        parent: tk.Misc,
        columns: tuple[tuple[str, str, int, bool], ...],
        on_row_click,
        line_spacing: int = 4,
        row_gap: int = 0,
    ) -> None:
        """columns: (ключ, заголовок, ширина в символах, растягивать)."""
        super().__init__(parent)
        self._on_row_click = on_row_click
        self._line_rows: list[int] = []
        self.texts: dict[str, tk.Text] = {}

        style = ttk.Style(self)
        style.configure("PreviewHeading.TLabel", padding=(6, 4), relief=tk.RIDGE)

        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.grid(row=0, column=0, sticky=tk.NSEW)

        self.y_scroll = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._yview)
        self.y_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        for key, title, width, stretch in columns:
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
                spacing1=line_spacing,
                spacing3=line_spacing,
                cursor="arrow",
                takefocus=0,
                exportselection=False,
                yscrollcommand=self._on_text_scroll,
            )
            text.pack(fill=tk.BOTH, expand=True)
            if key == "selected":
                text.tag_configure("center", justify=tk.CENTER)

            # Отступ между строками таблицы, занимающими несколько строк текста
            text.tag_configure("row_start", spacing1=line_spacing + row_gap)
            # Цвета строк (ниже по приоритету)
            text.tag_configure("changed", foreground="#202020")
            text.tag_configure("unchanged", foreground="#666666")
            text.tag_configure("conflict", foreground="#b00020", background="#fdecea")
            text.tag_configure("renamed", foreground="#2e7d32")
            # Подсветка частей имени (выше по приоритету)
            text.tag_configure("added", foreground="#1b5e20", background="#c8f2c2")
            text.tag_configure("removed", foreground="#b00020", background="#f8d0d0", overstrike=True)
            text.tag_configure("modified", foreground="#0d47a1", background="#cfe2ff")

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
        if bbox is not None and bbox[1] <= event.y < bbox[1] + bbox[3] and 1 <= line <= len(self._line_rows):
            self._on_row_click(self._line_rows[line - 1])
        return "break"

    def set_rows(self, rows: list[dict[str, list[list[tuple[str, str]]]]], row_tags: list[str]) -> None:
        """rows: для каждой строки словарь колонка -> строки текста, строка — список (текст, тег части)."""
        first_visible = next(iter(self.texts.values())).yview()[0]
        heights = [max(len(lines) for lines in row.values()) for row in rows]
        self._line_rows = [idx for idx, height in enumerate(heights) for _ in range(height)]
        for key, text in self.texts.items():
            extra = ("center",) if key == "selected" else ()
            args: list = []
            for row, row_tag, height in zip(rows, row_tags, heights):
                lines = row[key]
                for line_no in range(height):
                    line_tags = (row_tag, "row_start") if line_no == 0 else (row_tag,)
                    for chunk, part_tag in lines[line_no] if line_no < len(lines) else ():
                        args.extend((chunk, line_tags + (part_tag,) + extra))
                    args.extend(("\n", line_tags + extra))
            text.configure(state=tk.NORMAL)
            text.delete("1.0", tk.END)
            if args:
                text.insert(tk.END, *args)
            text.configure(state=tk.DISABLED)
            text.yview_moveto(first_visible)
