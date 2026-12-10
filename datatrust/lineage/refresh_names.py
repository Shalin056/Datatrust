"""
refresh_names.py — the NETWORK step of the lineage pipeline: finds every dataset name mentioned
in the cards (source_datasets values and huggingface.co/datasets links) and asks the HF API about
the ones not seen before, saving the answers in data/raw/name_resolutions.json.

Why separate: the Spark graph job (build_graph.py) then runs fully OFFLINE from that file —
the same split as "collector (network) -> pipeline (computation)" in Steps 3 and 4.

Run (Windows or Docker; needs internet, uses HF_TOKEN from .env if present):
  python -m datatrust.lineage.refresh_names

Imports / uses: datatrust/lineage/extract_links.py, name_resolver.py,
                datatrust/collector/hf_client.py, datatrust/config.py, duckdb,
                data/clean/datasets.parquet, data/raw/cards.jsonl
Used by: you (command line), before datatrust/lineage/build_graph.py; later the scheduled refresh
"""

import json
import sys

import duckdb

from datatrust.collector.hf_client import HFClient
from datatrust.config import load_settings, project_path
from datatrust.lineage.extract_links import extract_links, load_lineage_rules
from datatrust.lineage.name_resolver import NameResolver

NAME_CACHE = "data/raw/name_resolutions.json"


# Reads every dataset's ID, source_datasets field and whether it has a README.
# Inputs: parquet_glob — path pattern of the clean table.
# Returns: list of (dataset_id, source_datasets, has_card).
def read_datasets(parquet_glob):
    # "?" is filled in by DuckDB itself, so a "'" in a folder name can't break the query (L6).
    query = "SELECT dataset_id, source_datasets, has_card FROM read_parquet(?)"
    return duckdb.sql(query, params=[parquet_glob]).fetchall()


# Reads README texts, using each dataset's newest real answer (later lines are newer tries;
# "error" rows are skipped so they never hide a card saved earlier).
# Inputs: path — data/raw/cards.jsonl.
# Returns: {dataset_id: card_text}, only for datasets whose newest answer is "ok".
def read_card_texts(path):
    newest = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            if row["status"] != "error":
                newest[row["dataset_id"]] = row
    return {
        dataset_id: row["card_text"] for dataset_id, row in newest.items() if row["status"] == "ok"
    }


# Runs the structured extractor on every documented dataset with an ONLINE resolver, which
# fills the cache as a side effect. Phrases need no network, so they are not run here.
# Inputs: rows — from read_datasets(); cards — from read_card_texts(); resolver; rules.
# Returns: number of datasets processed.
def resolve_all_names(rows, cards, resolver, rules):
    processed = 0
    for dataset_id, source_values, has_card in rows:
        if not has_card:
            continue
        extract_links(dataset_id, source_values, cards.get(dataset_id), resolver.resolve, rules)
        processed += 1
    return processed


# Runs the refresh. The cache is saved even if something goes wrong half-way (audit M1),
# so minutes of answers are never thrown away.
# Inputs: none.
# Returns: 0 if every name was looked up, 1 if some lookups failed (run again to retry them).
def main():
    settings = load_settings()
    table = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet" / "*.parquet"
    rows = read_datasets(table.as_posix())
    cards = read_card_texts(project_path(settings["paths"]["raw_dir"]) / "cards.jsonl")

    resolver = NameResolver(
        [row[0] for row in rows],
        client=HFClient(token=settings["hf_token"]),
        cache_path=project_path(NAME_CACHE),
    )
    before = len(resolver.cache)
    try:
        processed = resolve_all_names(rows, cards, resolver, load_lineage_rules())
    finally:
        resolver.save()

    found = sum(1 for value in resolver.cache.values() if value)
    print(f"Datasets scanned: {processed}")
    print(f"Names in cache: {len(resolver.cache)} ({len(resolver.cache) - before} new), "
          f"{found} resolve to a dataset, {len(resolver.cache) - found} do not exist")
    if resolver.failed:
        print(f"WARNING: {len(resolver.failed)} names could not be looked up (network/API errors), "
              f"e.g. {resolver.failed[:3]}. They were not cached; run this again to retry them.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
