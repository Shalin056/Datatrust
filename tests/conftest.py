"""
conftest.py — shared test helpers. pytest loads this file automatically before tests run.
Here we build a FAKE internet connection, so tests never call the real Hugging Face API
(tests stay fast, free, and give the same result every time).

It also builds a tiny FAKE PROJECT folder, so a job's main() can run without touching real data.

Imports / uses: pytest, duckdb
Used by: most files in tests/
"""

import json

import duckdb
import pytest

# The parts of configs/settings.yaml that the jobs' main() functions read.
FAKE_SETTINGS = {
    "paths": {"raw_dir": "data/raw", "clean_dir": "data/clean", "output_dir": "data/output"},
    "collect": {"max_datasets": 2, "page_size": 10, "sort_by": "downloads",
                "max_card_chars": 1000},
    "http": {"timeout_seconds": 1, "max_retries": 1},
    "hf_token": None,
}


class FakeResponse:
    # Pretends to be a requests.Response with just the parts our code reads.
    # Inputs: status_code — e.g. 200; json_data — what .json() returns; text — body text;
    #         headers — dict of headers; next_url — address of the next page, if any.
    # Returns: nothing (builds the object).
    def __init__(self, status_code=200, json_data=None, text="", headers=None, next_url=None):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {}
        self.encoding = None
        self.links = {"next": {"url": next_url}} if next_url else {}

    # Returns the fake JSON body.
    def json(self):
        return self._json_data


class FakeSession:
    # Pretends to be a requests.Session. It hands back prepared answers in order
    # and remembers every URL it was asked for, so tests can check them.
    # Inputs: responses — list of FakeResponse objects, or exceptions to raise.
    # Returns: nothing (builds the object).
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    # Records the call and returns (or raises) the next prepared answer.
    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params})
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


# Replaces time.sleep with a fake, so retry tests finish instantly.
# The waits that would have happened are stored in a list the test can inspect.
@pytest.fixture
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr("datatrust.collector.hf_client.time.sleep", waits.append)
    return waits


# Makes jobs work inside a temporary project folder instead of the real one. The folder name has
# a "'" in it on purpose: pasted into SQL text, it would break the query (audit finding L6).
# Returns: a function — call it with the modules under test; it returns the folder.
@pytest.fixture
def fake_project(monkeypatch, tmp_path):
    root = tmp_path / "o'neil"
    root.mkdir()

    def use(*modules):
        for module in modules:
            monkeypatch.setattr(module, "load_settings", lambda: FAKE_SETTINGS)
            monkeypatch.setattr(module, "project_path", lambda path: root / path)
        return root

    return use


# Writes a Parquet table the way Spark does: a folder with one part file inside.
# Inputs: folder — where the table goes; select — a SQL query that gives its rows.
# Returns: the path pattern of the table ("folder/*.parquet").
def write_table(folder, select):
    folder.mkdir(parents=True)
    duckdb.sql(select).write_parquet((folder / "part-0.parquet").as_posix())
    return (folder / "*.parquet").as_posix()


# Writes the clean table and the cards of a tiny collection:
#   mom/nc  non-commercial parent, no README
#   kid/a   MIT, its card header says it was built from mom/nc
#   kid/b   MIT, its README only says "see also" mom/nc
# Inputs: root — the folder from fake_project().
# Returns: the path pattern of the clean table.
def write_tiny_collection(root):
    raw_dir = root / "data" / "raw"
    raw_dir.mkdir(parents=True)
    cards = [
        {"dataset_id": "kid/a", "status": "ok", "card_text": "# A\nSmall."},
        {"dataset_id": "kid/b", "status": "ok",
         "card_text": "See also https://huggingface.co/datasets/mom/nc"},
    ]
    (raw_dir / "cards.jsonl").write_text(
        "".join(json.dumps(card) + "\n" for card in cards), encoding="utf-8")
    return write_table(root / "data" / "clean" / "datasets.parquet", """
        SELECT *, NULL::VARCHAR AS sources_text, false AS likely_not_a_dataset FROM (VALUES
            ('mom/nc', 100, false, []::VARCHAR[], 'non_commercial', ['cc-by-nc-4.0'], NULL),
            ('kid/a', 10, true, ['extended|mom/nc'], 'permissive', ['mit'], 'Small.'),
            ('kid/b', 5, true, []::VARCHAR[], 'permissive', ['mit'], 'Derived from things.')
        ) AS t(dataset_id, downloads, has_card, source_datasets, license_category,
               license_ids, description_text)
    """)
