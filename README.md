# Bulk File Renamer

A cross-platform GUI app for renaming many files at once. Works on Windows, macOS and Linux, using only the Python standard library (Tkinter).

![Screenshot](readme/screen-test-data.png)

## Features

- **Date**: add the file's creation date, or move a date found in the name (`IMG_20240315_142530`, `31.12.2025 at 09.15`, `2023-07-04`, …) to the start as `2024-03-15_14-25_name`
- **Find and replace**: spaces to `_` preset, plain text or regex, optional match case
- **Prefix / suffix**, **numbering** (start, step, digits, position)
- **Name case** (lower, upper, title, capitalize) and **new extension**
- **Live preview**: changes are highlighted line by line or in two columns, and conflicts (duplicate names, existing files, invalid characters, empty names) are flagged before renaming
- **Safe rename**: files are renamed in two steps through temporary names, so swaps and chains work; **Undo last** restores the previous names

## Usage

```bash
python3 bulk_renamer.py [folder]
```

If you start it from a terminal without a folder, it opens the current directory. Files load unselected: tick rows or use **Select all**, check the preview, then click **Rename selected**.

Requires Python 3.8+ with Tkinter (on Debian/Ubuntu: `sudo apt install python3-tk`).
