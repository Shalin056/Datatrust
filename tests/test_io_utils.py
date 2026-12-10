"""
test_io_utils.py — checks writing, appending, and reading JSONL files.

Imports / uses: datatrust/io_utils.py
Used by: pytest
"""

from datatrust.io_utils import append_jsonl, read_jsonl, write_jsonl


def test_write_then_read(tmp_path):
    path = tmp_path / "out.jsonl"
    write_jsonl([{"a": 1}, {"a": 2}], path)
    assert read_jsonl(path) == [{"a": 1}, {"a": 2}]


def test_append_adds_lines(tmp_path):
    path = tmp_path / "out.jsonl"
    append_jsonl({"a": 1}, path)
    append_jsonl({"a": 2}, path)
    assert len(read_jsonl(path)) == 2


def test_read_skips_broken_last_line(tmp_path):
    # Simulates a crash in the middle of writing a line.
    path = tmp_path / "out.jsonl"
    path.write_text('{"a": 1}\n{"a": 2', encoding="utf-8")
    assert read_jsonl(path) == [{"a": 1}]


def test_read_missing_file_returns_empty(tmp_path):
    assert read_jsonl(tmp_path / "nope.jsonl") == []


def test_non_english_text_survives(tmp_path):
    path = tmp_path / "out.jsonl"
    write_jsonl([{"text": "日本語 – café"}], path)
    assert read_jsonl(path)[0]["text"] == "日本語 – café"


# Audit finding L4: skipped lines must never go unnoticed.
def test_half_written_last_line_is_only_an_info(tmp_path, caplog):
    path = tmp_path / "out.jsonl"
    path.write_text('{"a": 1}\n{"a": 2', encoding="utf-8")
    with caplog.at_level("INFO"):
        read_jsonl(path)
    assert [record.levelname for record in caplog.records] == ["INFO"]


def test_broken_line_in_the_middle_is_a_warning(tmp_path, caplog):
    path = tmp_path / "out.jsonl"
    path.write_text('{"a": 1}\n{"a": oops\n{"a": 3}\n', encoding="utf-8")
    assert read_jsonl(path) == [{"a": 1}, {"a": 3}]
    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "[2]" in caplog.text  # says WHICH line


def test_good_file_logs_nothing(tmp_path, caplog):
    path = tmp_path / "out.jsonl"
    write_jsonl([{"a": 1}], path)
    with caplog.at_level("INFO"):
        read_jsonl(path)
    assert caplog.records == []


# After a crash left half a line, the next record must start on a fresh line.
def test_append_after_a_crash_loses_only_the_half_line(tmp_path):
    path = tmp_path / "out.jsonl"
    path.write_text('{"a": 1}\n{"a": 2', encoding="utf-8")
    append_jsonl({"a": 3}, path)
    append_jsonl({"a": 4}, path)
    assert read_jsonl(path) == [{"a": 1}, {"a": 3}, {"a": 4}]
