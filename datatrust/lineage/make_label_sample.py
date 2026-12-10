"""
make_label_sample.py — picks 100 real datasets for YOU to label by hand, and writes them to
data/labels/lineage_gold.csv with empty columns to fill in.

Why: our lineage detector (Step 5.2) will make mistakes. The only honest way to know how many
is to compare it against answers a human checked ("gold" labels) and report precision and recall.

The sample is spread over four groups ("strata"), 25 datasets each, so the test covers easy AND
hard cases, including datasets that should have NO parents (to catch false alarms):
  source_field  the card header names parent datasets (source_datasets, not "original")
  hf_link       the description/sources text links to another HF dataset
  phrase        the text says "based on", "derived from", ... but has no HF link
  no_signal     none of the above

Run (on Windows, no Docker needed — DuckDB reads the Parquet file):
  python -m datatrust.lineage.make_label_sample

Imports / uses: duckdb, data/clean/datasets.parquet (from Step 4.5), datatrust/config.py
Used by: you (command line); data/labels/lineage_gold.csv is read by datatrust/lineage/evaluate.py
"""

import argparse
import csv
import random
import re
import sys

import duckdb

from datatrust.config import load_settings, project_path

STRATA = ["source_field", "hf_link", "phrase", "no_signal"]
PER_STRATUM = 25
# A fixed "seed" makes the random choice repeatable: same data + same seed = same sample.
SEED = 42
SNIPPET_CHARS = 400

HF_LINK = re.compile(r"huggingface\.co/datasets/[\w.\-]+/[\w.\-]+")
PHRASES = re.compile(
    r"\b(based on|derived from|built (on|from)|subset of|translated from|"
    r"filtered (version|from)|curated from|sourced from|collected from)\b",
    re.IGNORECASE,
)

# Columns of the labels file. The first five are filled by this script; the rest by you.
LABEL_COLUMNS = [
    "dataset_id",
    "stratum",
    "url",
    "source_datasets_field",
    "text_snippet",
    "true_parents",
    "external_sources",
    "confidence",
    "notes",
]


# Reads the candidate datasets from the clean Parquet table with a DuckDB SQL query.
# Only real, documented datasets are candidates (has a README, not flagged as junk).
# Inputs: parquet_glob — path pattern of the Parquet file(s).
# Returns: list of dicts with dataset_id, source_datasets, sources_text, description_text.
def load_candidates(parquet_glob):
    # "?" is filled in by DuckDB itself, so a "'" in a folder name can't break the query (L6).
    query = """
        SELECT dataset_id, source_datasets, sources_text, description_text
        FROM read_parquet(?)
        WHERE has_card AND NOT likely_not_a_dataset
        ORDER BY dataset_id
    """
    result = duckdb.sql(query, params=[parquet_glob])
    columns = result.columns
    return [dict(zip(columns, values, strict=True)) for values in result.fetchall()]


# Puts one dataset into exactly one stratum, checking the strongest signal first.
# Inputs: row — dict from load_candidates().
# Returns: one of STRATA.
def assign_stratum(row):
    parents = [value for value in (row["source_datasets"] or []) if value != "original"]
    if parents:
        return "source_field"
    text = (row["sources_text"] or "") + "\n" + (row["description_text"] or "")
    if HF_LINK.search(text):
        return "hf_link"
    if PHRASES.search(text):
        return "phrase"
    return "no_signal"


# Picks up to `per_stratum` datasets at random from each stratum.
# Inputs: rows — candidates; per_stratum — how many per group; seed — for repeatability.
# Returns: list of (stratum, row) pairs, grouped by stratum in STRATA order.
def pick_sample(rows, per_stratum=PER_STRATUM, seed=SEED):
    groups = {stratum: [] for stratum in STRATA}
    for row in rows:
        groups[assign_stratum(row)].append(row)

    chooser = random.Random(seed)
    sample = []
    for stratum in STRATA:
        members = groups[stratum]
        chosen = chooser.sample(members, min(per_stratum, len(members)))
        sample.extend((stratum, row) for row in sorted(chosen, key=lambda r: r["dataset_id"]))
    return sample


# Builds one line of the labels file, with the columns you fill in left empty.
# Inputs: stratum — group name; row — dict from load_candidates().
# Returns: dict with every name in LABEL_COLUMNS.
def make_label_row(stratum, row):
    text = (row["sources_text"] or row["description_text"] or "").replace("\n", " ")
    return {
        "dataset_id": row["dataset_id"],
        "stratum": stratum,
        "url": f"https://huggingface.co/datasets/{row['dataset_id']}",
        "source_datasets_field": "; ".join(row["source_datasets"] or []),
        "text_snippet": " ".join(text.split())[:SNIPPET_CHARS],
        "true_parents": "",
        "external_sources": "",
        "confidence": "",
        "notes": "",
    }


# Writes the labels file. Refuses to replace an existing file unless force=True,
# because that file will hold YOUR hand-made labels.
# Inputs: label_rows — list of dicts; path — output CSV; force — allow overwriting.
# Returns: nothing. Raises FileExistsError if the file exists and force is False.
def write_labels(label_rows, path, force=False):
    if path.exists() and not force:
        raise FileExistsError(f"{path} already exists. Use --force only if you want to lose it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # "utf-8-sig" adds a tiny marker at the start so Excel shows non-English text correctly.
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=LABEL_COLUMNS)
        writer.writeheader()
        writer.writerows(label_rows)


# Runs the sampling step.
# Inputs: argv — optional command-line words (used by tests).
# Returns: 0 if it worked, 1 if something is missing or the file already exists.
def main(argv=None):
    parser = argparse.ArgumentParser(description="Pick datasets to label for lineage.")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing labels file")
    args = parser.parse_args(argv)

    settings = load_settings()
    parquet_path = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet"
    labels_path = project_path("data/labels/lineage_gold.csv")
    if not parquet_path.exists():
        print(f"Missing {parquet_path}. Run the cleaning job first (Step 4.5).")
        return 1

    # DuckDB understands forward slashes on every system, so we convert the Windows path.
    rows = load_candidates((parquet_path / "*.parquet").as_posix())
    sample = pick_sample(rows)
    label_rows = [make_label_row(stratum, row) for stratum, row in sample]
    try:
        write_labels(label_rows, labels_path, args.force)
    except FileExistsError as error:
        print(error)
        return 1

    counts = {stratum: sum(1 for s, _ in sample if s == stratum) for stratum in STRATA}
    print(f"Candidates: {len(rows)} real, documented datasets")
    print(f"Wrote {len(sample)} rows to {labels_path}: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
