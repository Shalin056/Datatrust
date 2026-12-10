"""
test_run_collect.py — checks the collect command: its options (audit L1: --limit must be a whole
number above 0) and the whole run with a fake client (audit M4).

Imports / uses: datatrust/collector/run_collect.py, hf_client.py, datatrust/io_utils.py,
                tests/conftest.py (fake_project)
Used by: pytest
"""

import pytest

from datatrust.collector import run_collect
from datatrust.collector.hf_client import HFClientError
from datatrust.collector.run_collect import parse_args
from datatrust.io_utils import append_jsonl, read_jsonl


def test_limit_is_read():
    assert parse_args(["--limit", "50"]).limit == 50
    assert parse_args([]).limit is None  # not given: the settings file decides


@pytest.mark.parametrize("bad", ["0", "-5", "ten", "2.5"])
def test_bad_limit_stops_with_a_message(bad, capsys):
    with pytest.raises(SystemExit):
        parse_args(["--limit", bad])
    assert "--limit must be" in capsys.readouterr().err


class FakeClient:
    # Pretends to be an HFClient: hands back prepared datasets, and one README for each.
    # Inputs: ids — dataset IDs the API lists; error — raise HFClientError instead.
    def __init__(self, ids=(), error=False):
        self.ids = ids
        self.error = error
        self.card_urls = []

    # Yields the dataset list, or fails like a dead network.
    def get_paged_json(self, url, params=None):
        if self.error:
            raise HFClientError("no network")
        for dataset_id in self.ids:
            yield {"id": dataset_id, "lastModified": "2020-01-01T00:00:00.000Z"}

    # Returns (status, text) of one README.
    def get_text(self, url):
        self.card_urls.append(url)
        return 200, "# Card"


# Prepares a run in the fake project with a fake client.
# Returns: the raw data folder.
def prepare(monkeypatch, fake_project, client):
    root = fake_project(run_collect)
    monkeypatch.setattr(run_collect, "HFClient", lambda **options: client)
    return root / "data" / "raw"


def test_main_saves_datasets_and_cards(monkeypatch, fake_project):
    raw = prepare(monkeypatch, fake_project, FakeClient(["a/x", "b/y", "c/z"]))
    assert run_collect.main([]) == 0
    # The fake settings say max_datasets: 2.
    assert [row["dataset_id"] for row in read_jsonl(raw / "datasets.jsonl")] == ["a/x", "b/y"]
    assert [row["status"] for row in read_jsonl(raw / "cards.jsonl")] == ["ok", "ok"]


def test_main_limit_and_skip_cards(monkeypatch, fake_project):
    client = FakeClient(["a/x", "b/y"])
    raw = prepare(monkeypatch, fake_project, client)
    assert run_collect.main(["--limit", "1", "--skip-cards"]) == 0
    assert len(read_jsonl(raw / "datasets.jsonl")) == 1
    assert client.card_urls == []


def test_main_stops_if_the_list_fails(monkeypatch, fake_project):
    raw = prepare(monkeypatch, fake_project, FakeClient(error=True))
    assert run_collect.main([]) == 1
    assert not (raw / "datasets.jsonl").exists()  # nothing half-done is saved


# Saved cards are kept on a normal run, and deleted first with --fresh.
@pytest.mark.parametrize("options, downloads", [([], 0), (["--fresh"], 1)])
def test_main_fresh(monkeypatch, fake_project, options, downloads):
    client = FakeClient(["a/x"])
    raw = prepare(monkeypatch, fake_project, client)
    append_jsonl({"dataset_id": "a/x", "status": "ok", "card_text": "saved",
                  "fetched_at": "2026-10-18T12:00:00+00:00"}, raw / "cards.jsonl")
    assert run_collect.main(options) == 0
    assert len(client.card_urls) == downloads
    assert len(read_jsonl(raw / "cards.jsonl")) == 1
