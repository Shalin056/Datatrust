"""
test_jobs_end_to_end_spark.py — runs EVERY pipeline job's main() in order on a tiny fake project
(3 datasets), the way you run them by hand, and checks that the results fit together:

  inspect_raw -> clean_metadata -> build_graph -> license_conflicts (DuckDB)
              -> license_conflicts_spark -> duplicates

The other tests check the pieces; this one checks the code that ties them together (audit M4).

Run inside Docker (PySpark lives only there):
  docker compose run --rm pipeline pytest tests/spark -v
On Windows this file is skipped automatically.

Imports / uses: every job listed above, datatrust/collector/fetch_datasets.py (to_record),
                datatrust/io_utils.py, tests/conftest.py (FAKE_SETTINGS), duckdb, pyspark
Used by: pytest
"""

import sys

import duckdb
import pytest

# Skip this whole file when PySpark is not installed (the Windows .venv).
pytest.importorskip("pyspark")

from datatrust.checks import (  # noqa: E402 (must come after the skip check)
    duplicates,
    license_conflicts,
    license_conflicts_spark,
)
from datatrust.checks.card_text import load_duplicate_rules  # noqa: E402
from datatrust.collector.fetch_datasets import to_record  # noqa: E402
from datatrust.io_utils import write_jsonl  # noqa: E402
from datatrust.lineage import build_graph  # noqa: E402
from datatrust.pipelines import clean_metadata, inspect_raw  # noqa: E402
from tests.conftest import FAKE_SETTINGS  # noqa: E402

TIME = "2026-10-18T12:00:00+00:00"
# In the order they must run: each one reads what the ones before it wrote.
JOBS = [inspect_raw, clean_metadata, build_graph, license_conflicts, license_conflicts_spark,
        duplicates]
LONG_CARD = "## Dataset Summary\n" + " ".join(f"word{number}" for number in range(60))


# Builds one raw dataset row, through the collector's own to_record().
# Inputs: dataset_id; license_id; header — the card header as a dict.
# Returns: dict, one line of datasets.jsonl.
def raw_dataset(dataset_id, license_id, header):
    item = {"id": dataset_id, "author": dataset_id.split("/")[0], "downloads": 10, "likes": 1,
            "tags": [f"license:{license_id}", "library:datasets"], "cardData": header,
            "createdAt": TIME, "lastModified": TIME, "gated": False}
    return to_record(item, TIME)


# Builds one raw card row. Returns: dict, one line of cards.jsonl.
def raw_card(dataset_id, card_text):
    return {"dataset_id": dataset_id, "status": "ok", "http_status": 200,
            "card_text": card_text, "truncated": False, "fetched_at": TIME}


# Points every job at a temporary project folder (undone after this file's tests).
# The duplicates job ignores text found in more than 2% of cards; with 3 cards that would be ALL
# shared text, so that one setting is changed to 100%.
@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("project")
    rules = dict(load_duplicate_rules(), boilerplate_card_share=1.0)
    with pytest.MonkeyPatch.context() as patch:
        for job in JOBS:
            patch.setattr(job, "load_settings", lambda: FAKE_SETTINGS)
            patch.setattr(job, "project_path", lambda path: root / path)
        patch.setattr(duplicates, "load_duplicate_rules", lambda: rules)
        yield root


# The tiny collection: a non-commercial parent, an MIT child built from it, and a copied card.
# Returns: (project folder, {job name: exit code}).
@pytest.fixture(scope="module")
def finished(project):
    raw = project / "data" / "raw"
    write_jsonl([
        raw_dataset("big/parent", "cc-by-nc-4.0", {}),
        raw_dataset("small/child", "mit", {"source_datasets": ["extended|big/parent"]}),
        raw_dataset("other/copycat", "mit", {}),
    ], raw / "datasets.jsonl")
    write_jsonl([
        raw_card("big/parent", LONG_CARD),
        raw_card("small/child", "## Usage\nA short card."),
        raw_card("other/copycat", LONG_CARD),
    ], raw / "cards.jsonl")

    options = {duplicates: ["--check-recall"], license_conflicts_spark: ["--explain"]}
    codes = {}
    with pytest.MonkeyPatch.context() as patch:
        for job in JOBS:
            patch.setattr(sys, "argv", ["job", *options.get(job, [])])
            codes[job.__name__.split(".")[-1]] = job.main()
    return project, codes


# Reads columns of an output table with DuckDB (Spark is already stopped here).
# Inputs: path — a Parquet file or Spark folder; columns — SQL column list.
# Returns: list of rows, sorted.
def read_rows(path, columns):
    pattern = path / "*.parquet" if path.is_dir() else path
    query = f"SELECT {columns} FROM read_parquet(?) ORDER BY ALL"
    return duckdb.sql(query, params=[pattern.as_posix()]).fetchall()


# Must be the first test: it runs before `finished` writes any input.
@pytest.mark.parametrize("job", JOBS, ids=lambda job: job.__name__.split(".")[-1])
def test_missing_inputs_stop_with_one(job, project, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["job"])
    assert job.main() == 1
    assert "Missing" in capsys.readouterr().out


def test_every_job_succeeds(finished):
    _root, codes = finished
    assert len(codes) == len(JOBS)
    assert set(codes.values()) == {0}  # license_conflicts_spark returns 1 if DuckDB disagrees


def test_clean_table(finished):
    root, _codes = finished
    rows = read_rows(root / "data/clean/datasets.parquet", "dataset_id, license_category")
    assert rows == [("big/parent", "non_commercial"), ("other/copycat", "permissive"),
                    ("small/child", "permissive")]


def test_lineage_edge_and_license_conflict(finished):
    root, _codes = finished
    output = root / "data/output"
    assert read_rows(output / "lineage_edges.parquet",
                     "child_id, parent_id, strength, parent_in_collection") == [
        ("small/child", "big/parent", "strong", True)]
    for name in (license_conflicts.OUTPUT_NAME, license_conflicts_spark.OUTPUT_NAME):
        assert read_rows(output / name, "child_id, status") == [("small/child", "conflict")]


def test_copied_card_is_found(finished):
    root, _codes = finished
    rows = read_rows(root / "data/output" / duplicates.OUTPUT_NAME,
                     "dataset_a, dataset_b, jaccard, is_near_duplicate, same_author")
    assert rows == [("big/parent", "other/copycat", 1.0, True, False)]
