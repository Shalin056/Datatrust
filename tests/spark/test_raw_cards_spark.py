"""
test_raw_cards_spark.py — checks that only the newest card row per dataset is kept
(audit finding H2: a retried card adds a second line to cards.jsonl).

Run inside Docker (PySpark lives only there):
  docker compose run --rm pipeline pytest tests/spark -v
On Windows they are skipped automatically.

Imports / uses: datatrust/pipelines/raw_cards.py, raw_schemas.py, spark_session.py, pyspark
Used by: pytest
"""

import json

import pytest

# Skip this whole file when PySpark is not installed (the Windows .venv).
pytest.importorskip("pyspark")

from datatrust.pipelines.raw_cards import (  # noqa: E402 (must come after the skip check)
    keep_latest_cards,
    read_latest_cards,
)
from datatrust.pipelines.raw_schemas import CARDS_SCHEMA  # noqa: E402
from datatrust.pipelines.spark_session import create_spark  # noqa: E402

EARLY = "2026-11-05T10:00:00+00:00"
LATE = "2026-11-06T09:00:00+00:00"


# Builds one raw card record shaped like fetch_cards.py's output.
# Inputs: dataset_id; status ("ok", "missing", "error"); fetched_at (ISO text or None).
# Returns: dict ready to become one row / one JSONL line.
def card(dataset_id, status, fetched_at):
    return {
        "dataset_id": dataset_id,
        "status": status,
        "http_status": {"ok": 200, "missing": 404}.get(status),
        "card_text": "text" if status == "ok" else None,
        "truncated": False,
        "fetched_at": fetched_at,
    }


# One Spark session shared by every test in this file (starting Spark takes a few seconds).
@pytest.fixture(scope="module")
def spark():
    session = create_spark("tests")
    yield session
    session.stop()


# Runs keep_latest_cards() on a list of card dicts.
# Returns: {dataset_id: status} — one entry per dataset if the function works.
def latest_status(spark, cards):
    rows = keep_latest_cards(spark.createDataFrame(cards, CARDS_SCHEMA)).collect()
    statuses = {row["dataset_id"]: row["status"] for row in rows}
    assert len(rows) == len(statuses), "more than one row for a dataset"
    return statuses


def test_retry_after_error_keeps_the_newer_row(spark):
    # The exact H2 case: error first, ok after the retry.
    assert latest_status(spark, [card("a/x", "error", EARLY), card("a/x", "ok", LATE)]) == {
        "a/x": "ok"
    }


def test_newest_row_wins_even_if_it_comes_first_in_the_file(spark):
    # File order must not matter, only fetched_at.
    cards = [card("a/x", "missing", LATE), card("a/x", "ok", EARLY)]
    assert latest_status(spark, cards) == {"a/x": "missing"}


def test_same_time_prefers_ok(spark):
    cards = [card("a/x", "error", EARLY), card("a/x", "ok", EARLY), card("a/x", "error", EARLY)]
    assert latest_status(spark, cards) == {"a/x": "ok"}


# Since Q2e changed cards are downloaded again, and that try can fail: an error must not
# hide the real answer saved earlier.
def test_newer_error_does_not_hide_an_older_answer(spark):
    cards = [card("a/x", "ok", EARLY), card("a/x", "error", LATE)]
    assert latest_status(spark, cards) == {"a/x": "ok"}


def test_only_errors_keeps_an_error(spark):
    assert latest_status(spark, [card("a/x", "error", EARLY), card("a/x", "error", LATE)]) == {
        "a/x": "error"
    }


def test_unreadable_time_goes_last(spark):
    cards = [card("a/x", "error", "not a date"), card("a/x", "ok", EARLY)]
    assert latest_status(spark, cards) == {"a/x": "ok"}


def test_datasets_with_one_row_are_untouched(spark):
    cards = [card("a/x", "ok", EARLY), card("b/y", "missing", LATE), card("c/z", "error", EARLY)]
    assert latest_status(spark, cards) == {"a/x": "ok", "b/y": "missing", "c/z": "error"}


def test_read_latest_cards_from_a_file(spark, tmp_path):
    path = tmp_path / "cards.jsonl"
    rows = [card("a/x", "error", EARLY), card("b/y", "ok", EARLY), card("a/x", "ok", LATE)]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = read_latest_cards(spark, path)
    assert result.columns == CARDS_SCHEMA.fieldNames()
    assert sorted((row["dataset_id"], row["status"]) for row in result.collect()) == [
        ("a/x", "ok"),
        ("b/y", "ok"),
    ]
