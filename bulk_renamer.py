#!/usr/bin/env python3
"""
Кроссплатформенное GUI-приложение для массового переименования файлов.
Работает на Windows, macOS и Linux (использует только стандартную библиотеку Python).

Запуск: python3 bulk_renamer.py [папка]
"""

from __future__ import annotations

import sys

from renamer.app import BulkRenamerApp
from renamer.startup import resolve_initial_folder


def main() -> None:
    app = BulkRenamerApp(initial_folder=resolve_initial_folder(sys.argv))
    app.mainloop()


if __name__ == "__main__":
    main()
