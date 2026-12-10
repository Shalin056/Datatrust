"""
test_refresh_names.py — checks that refresh_names keeps every answer even when some API lookups
fail (audit finding M1), using a fake API and tiny made-up inputs (no real files, no network).

Imports / uses: datatrust/lineage/refresh_names.py, datatrust/collector/hf_client.py,
                tests/conftest.py (FakeResponse, FakeSession, no_sleep)
Used by: pytest
"""

import json

from datatrust.collector.hf_client import HFClient
from datatrust.lineage import refresh_names
from tests.conftest import FakeResponse, FakeSession, write_tiny_collection


# Replaces the inputs of refresh_names.main() with tiny fakes.
# Inputs: monkeypatch, tmp_path — pytest helpers; answers — the fake API's answers, in order.
# Returns: the path where the name cache will be written.
def fake_inputs(monkeypatch, tmp_path, answers):
    rows = [("a/x", ["good/parent"], True), ("b/y", ["flaky/parent"], True)]
    session = FakeSession(answers)
    monkeypatch.setattr(refresh_names, "load_settings", lambda: {
        "paths": {"clean_dir": "clean", "raw_dir": "raw"}, "hf_token": None})
    monkeypatch.setattr(refresh_names, "project_path", lambda path: tmp_path / path)
    monkeypatch.setattr(refresh_names, "read_datasets", lambda glob: rows)
    monkeypatch.setattr(refresh_names, "read_card_texts", lambda path: {})
    monkeypatch.setattr(refresh_names, "HFClient",
                        lambda token: HFClient(session=session, max_retries=1))
    return tmp_path / refresh_names.NAME_CACHE


def test_failed_lookup_keeps_the_other_answers(monkeypatch, tmp_path, no_sleep, capsys):
    cache = fake_inputs(monkeypatch, tmp_path, [
        FakeResponse(200, json_data={"id": "good/parent"}),
        FakeResponse(503),  # flaky/parent: fails on its only attempt
    ])
    assert refresh_names.main() == 1  # tells the caller something failed
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved == {"good/parent": "good/parent"}  # kept; the failed name is NOT cached
    assert "1 names could not be looked up" in capsys.readouterr().out


def test_all_lookups_ok_returns_zero(monkeypatch, tmp_path, no_sleep):
    cache = fake_inputs(monkeypatch, tmp_path, [
        FakeResponse(200, json_data={"id": "good/parent"}),
        FakeResponse(404),  # does not exist: a real answer, cached as None
    ])
    assert refresh_names.main() == 0
    assert json.loads(cache.read_text(encoding="utf-8")) == {
        "good/parent": "good/parent", "flaky/parent": None}


# Later lines are newer tries; an "error" never hides a card saved earlier, and a card that is
# now missing loses its old text.
def test_read_card_texts_uses_the_newest_real_answer(tmp_path):
    path = tmp_path / "cards.jsonl"
    rows = [
        {"dataset_id": "a/x", "status": "ok", "card_text": "old"},
        {"dataset_id": "a/x", "status": "ok", "card_text": "new"},
        {"dataset_id": "b/y", "status": "ok", "card_text": "kept"},
        {"dataset_id": "b/y", "status": "error", "card_text": None},
        {"dataset_id": "c/z", "status": "ok", "card_text": "gone"},
        {"dataset_id": "c/z", "status": "missing", "card_text": None},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert refresh_names.read_card_texts(path) == {"a/x": "new", "b/y": "kept"}


def test_read_datasets_from_parquet(fake_project):
    table = write_tiny_collection(fake_project(refresh_names))
    assert sorted(refresh_names.read_datasets(table)) == [
        ("kid/a", ["extended|mom/nc"], True), ("kid/b", [], True), ("mom/nc", [], False)]
