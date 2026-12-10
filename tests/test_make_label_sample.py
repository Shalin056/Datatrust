"""
test_make_label_sample.py — checks how datasets are grouped and sampled for hand labeling.

Imports / uses: datatrust/lineage/make_label_sample.py, tests/conftest.py (fake_project)
Used by: pytest
"""

import csv

import pytest

from datatrust.lineage import make_label_sample
from datatrust.lineage.make_label_sample import (
    LABEL_COLUMNS,
    assign_stratum,
    make_label_row,
    pick_sample,
    write_labels,
)
from tests.conftest import write_tiny_collection


# Builds one fake candidate row like load_candidates() returns.
def candidate(dataset_id, source_datasets=None, sources_text=None, description_text=None):
    return {
        "dataset_id": dataset_id,
        "source_datasets": source_datasets or [],
        "sources_text": sources_text,
        "description_text": description_text,
    }


def test_source_field_is_strongest_signal():
    row = candidate("a/b", ["extended|squad"], "based on https://huggingface.co/datasets/x/y")
    assert assign_stratum(row) == "source_field"


def test_original_alone_is_not_a_parent():
    assert assign_stratum(candidate("a/b", ["original"])) == "no_signal"


def test_hf_link_and_phrase_strata():
    link = candidate("a/b", sources_text="See huggingface.co/datasets/rajpurkar/squad")
    phrase = candidate("a/c", description_text="This set is Derived From SQuAD.")
    assert assign_stratum(link) == "hf_link"
    assert assign_stratum(phrase) == "phrase"


def test_sample_is_repeatable_and_capped():
    rows = [candidate(f"user/data{i}") for i in range(40)]
    first = pick_sample(rows, per_stratum=5, seed=1)
    second = pick_sample(rows, per_stratum=5, seed=1)
    assert first == second  # same seed -> same sample
    assert len(first) == 5  # all rows are "no_signal", capped at 5


def test_small_stratum_takes_everything():
    rows = [candidate("only/one", ["extended|squad"])]
    assert pick_sample(rows, per_stratum=25) == [("source_field", rows[0])]


def test_label_row_has_empty_columns_to_fill():
    row = make_label_row("hf_link", candidate("a/b", ["original"], "line one\nline two"))
    assert set(row) == set(LABEL_COLUMNS)
    assert row["url"] == "https://huggingface.co/datasets/a/b"
    assert row["text_snippet"] == "line one line two"
    assert row["true_parents"] == ""


def test_existing_labels_are_never_overwritten(tmp_path):
    path = tmp_path / "gold.csv"
    path.write_text("my precious labels", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_labels([], path)
    assert path.read_text(encoding="utf-8") == "my precious labels"


def test_written_file_reads_back(tmp_path):
    path = tmp_path / "gold.csv"
    row = make_label_row("phrase", candidate("a/b", sources_text="Café – 日本語"))
    write_labels([row], path)
    with open(path, encoding="utf-8-sig", newline="") as file:
        assert list(csv.DictReader(file))[0]["text_snippet"] == "Café – 日本語"


# The whole sampling run. A second run must refuse to replace the file (it holds labels).
def test_main_writes_the_sample_once(fake_project):
    root = fake_project(make_label_sample)
    assert make_label_sample.main([]) == 1  # no clean table yet
    write_tiny_collection(root)
    assert make_label_sample.main([]) == 0
    with open(root / "data/labels/lineage_gold.csv", encoding="utf-8-sig", newline="") as file:
        rows = [(row["dataset_id"], row["stratum"]) for row in csv.DictReader(file)]
    # mom/nc has no README, so it is not a candidate.
    assert rows == [("kid/a", "source_field"), ("kid/b", "phrase")]
    assert make_label_sample.main([]) == 1
