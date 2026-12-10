"""
io_utils.py — small helpers to read and write JSONL files.
JSONL ("JSON Lines") = one JSON object per line. We use it for raw data because we can
add one line at a time, so a crash never loses what was already saved.

Imports / uses: Python's built-in json and pathlib, datatrust/logging_setup.py
Used by: datatrust/collector/run_collect.py, datatrust/collector/fetch_cards.py
"""

import json
from pathlib import Path

from datatrust.logging_setup import get_logger

logger = get_logger("io_utils")


# Writes a list of dictionaries to a JSONL file, replacing the file if it exists.
# Inputs: records — list of dicts; path — where to save.
# Returns: the number of lines written.
def write_jsonl(records, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
    return len(records)


# Says whether a file stops in the middle of a line (a crash while writing it).
# Inputs: path — a pathlib.Path.
# Returns: True or False (False for a missing or empty file).
def ends_mid_line(path):
    if not path.exists() or path.stat().st_size == 0:
        return False
    with open(path, "rb") as file:
        file.seek(-1, 2)  # jump to one byte before the end
        return file.read(1) != b"\n"


# Adds ONE dictionary as a new line at the end of a JSONL file.
# If a crash left half a line there, we end it first. Otherwise the new record would be glued
# onto it, and BOTH would be unreadable.
# Inputs: record — a dict; path — the file to add to (created if missing).
# Returns: nothing.
def append_jsonl(record, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line_break = "\n" if ends_mid_line(path) else ""
    with open(path, "a", encoding="utf-8") as file:
        file.write(line_break + json.dumps(record, ensure_ascii=False) + "\n")


# Reads a JSONL file back into a list of dictionaries.
# Broken lines are skipped, but never silently (audit L4): a half-written LAST line is normal
# after a crash (info message); a broken line anywhere else means lost data (warning).
# Inputs: path — the file to read.
# Returns: list of dicts (empty list if the file does not exist).
def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    records = []
    broken_lines = []
    last_line = 0
    with open(path, encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            line = line.strip()
            if not line:
                continue
            last_line = number
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                broken_lines.append(number)
    if broken_lines == [last_line]:
        logger.info(f"Skipped a half-written last line in {path.name}")
    elif broken_lines:
        logger.warning(f"Skipped {len(broken_lines)} broken lines in {path.name} "
                       f"(line numbers start with {broken_lines[:5]})")
    return records
