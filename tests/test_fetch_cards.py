"""
test_fetch_cards.py — checks card downloading, status labels, truncation, resuming, and
downloading again the cards of datasets that changed (audit M2).

Imports / uses: datatrust/collector/fetch_cards.py, datatrust/collector/hf_client.py,
                datatrust/io_utils.py, tests/conftest.py
Used by: pytest
"""

import pytest

from datatrust.collector.fetch_cards import (
    card_status,
    fetch_all_cards,
    fetch_card,
    is_stale,
    load_saved_cards,
)
from datatrust.collector.hf_client import HFClient
from datatrust.io_utils import append_jsonl, read_jsonl
from tests.conftest import FakeResponse, FakeSession


def test_card_status_labels():
    assert card_status(200) == "ok"
    assert card_status(404) == "missing"
    assert card_status(401) == "no_access"
    assert card_status(403) == "no_access"
    assert card_status(None) == "error"


def test_fetch_card_ok():
    session = FakeSession([FakeResponse(200, text="---\nlicense: mit\n---\n# Hello")])
    card = fetch_card(HFClient(session=session), "user/data")
    assert card["status"] == "ok"
    assert card["card_text"].startswith("---")
    assert card["truncated"] is False
    assert session.calls[0]["url"].endswith("/datasets/user/data/resolve/main/README.md")


def test_fetch_card_truncates_long_text():
    session = FakeSession([FakeResponse(200, text="x" * 50)])
    card = fetch_card(HFClient(session=session), "user/data", max_chars=10)
    assert len(card["card_text"]) == 10
    assert card["truncated"] is True


def test_fetch_card_records_error_instead_of_crashing(no_sleep):
    session = FakeSession([FakeResponse(500)] * 2)
    card = fetch_card(HFClient(max_retries=2, session=session), "user/data")
    assert card["status"] == "error"
    assert card["card_text"] is None


def test_fetch_all_cards_resumes_and_retries_errors(tmp_path):
    cards_path = tmp_path / "cards.jsonl"
    # First run: "a" works, "b" is missing.
    session = FakeSession([FakeResponse(200, text="A"), FakeResponse(404)])
    fetch_all_cards(HFClient(session=session), ["a", "b"], cards_path)

    # Second run with one more dataset: only "c" should be downloaded.
    session = FakeSession([FakeResponse(200, text="C")])
    counts = fetch_all_cards(HFClient(session=session), ["a", "b", "c"], cards_path)
    assert counts["skipped"] == 2
    assert counts["ok"] == 1
    assert len(session.calls) == 1
    assert [row["dataset_id"] for row in read_jsonl(cards_path)] == ["a", "b", "c"]


SAVED = "2026-10-18T12:00:00+00:00"


@pytest.mark.parametrize(
    "fetched_at, last_modified, expected",
    [
        (SAVED, "2026-11-01T08:00:00.000Z", True),  # changed after we saved the card
        (SAVED, "2026-10-01T08:00:00.000Z", False),  # changed before: our card is current
        (SAVED, SAVED, False),  # same moment: not newer
        (SAVED, "2026-11-01T08:00:00", True),  # no time zone: taken as UTC
        (SAVED, None, False),  # unknown change time: keep what we have
        (None, "2026-11-01T08:00:00.000Z", False),  # unknown save time: keep it
        ("not a time", "2026-11-01T08:00:00.000Z", False),
    ],
)
def test_is_stale(fetched_at, last_modified, expected):
    assert is_stale(fetched_at, last_modified) is expected


def test_load_saved_cards_ignores_errors_and_keeps_newest(tmp_path):
    cards_path = tmp_path / "cards.jsonl"
    append_jsonl({"dataset_id": "a", "status": "ok", "fetched_at": "t1"}, cards_path)
    append_jsonl({"dataset_id": "a", "status": "missing", "fetched_at": "t2"}, cards_path)
    append_jsonl({"dataset_id": "b", "status": "error", "fetched_at": "t3"}, cards_path)
    assert load_saved_cards(cards_path) == {"a": "t2"}


# Audit M2: a card saved earlier is downloaded again only if its dataset changed since.
def test_changed_dataset_gets_its_card_again(tmp_path):
    cards_path = tmp_path / "cards.jsonl"
    session = FakeSession([FakeResponse(200, text="old A"), FakeResponse(200, text="B")])
    fetch_all_cards(HFClient(session=session), ["a", "b"], cards_path)
    fetched_at = read_jsonl(cards_path)[0]["fetched_at"]

    session = FakeSession([FakeResponse(200, text="new A")])
    last_modified = {"a": "2999-01-01T00:00:00.000Z", "b": fetched_at}  # only "a" changed
    counts = fetch_all_cards(HFClient(session=session), ["a", "b"], cards_path,
                             last_modified=last_modified)
    assert counts["refreshed"] == 1
    assert counts["skipped"] == 1
    assert len(session.calls) == 1 and "/datasets/a/" in session.calls[0]["url"]
    # The new card is added as a new line; readers keep the newest line per dataset.
    assert [(row["dataset_id"], row["card_text"]) for row in read_jsonl(cards_path)] == [
        ("a", "old A"), ("b", "B"), ("a", "new A")]
