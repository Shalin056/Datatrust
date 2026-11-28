"""
evaluate.py — grades the lineage detector against the labels in data/labels/lineage_gold.csv.

For each of 5 rules ("policies") it counts, over all (dataset, parent) pairs:
  TP  true positives   the detector found a parent that is in the labels      (right)
  FP  false positives  the detector found a parent that is NOT in the labels  (wrong)
  FN  false negatives  a labeled parent the detector did NOT find             (missed)
and turns them into:
  precision = TP / (TP + FP)   "when it says parent, how often is it right?"
  recall    = TP / (TP + FN)   "of the real parents, how many did it find?"
  F1        = one number that balances both

The labels were made by Claude (AI), not a human, so results are "against AI-made labels".

Run (Windows, no Docker; uses the HF API only for names not seen before):
  python -m datatrust.lineage.evaluate            # table for all policies
  python -m datatrust.lineage.evaluate --errors   # also list every wrong and missed parent

Imports / uses: datatrust/lineage/extract_links.py, phrase_links.py, name_resolver.py,
                datatrust/collector/hf_client.py, datatrust/config.py, duckdb,
                data/labels/lineage_gold.csv, data/clean/datasets.parquet, data/raw/cards.jsonl
Used by: you (command line), tests/test_evaluate.py
"""

import argparse
import csv
import json
import sys

import duckdb

from datatrust.collector.hf_client import HFClient
from datatrust.config import load_settings, project_path
from datatrust.lineage.extract_links import extract_links, load_lineage_rules
from datatrust.lineage.name_resolver import NameResolver
from datatrust.lineage.phrase_links import build_name_index

GOLD_FILE = "data/labels/lineage_gold.csv"
NAME_CACHE = "data/raw/name_resolutions.json"

# The rules compared. Written down BEFORE looking at any result, so the "best" rule cannot be
# chosen to flatter the numbers. uses_phrases says which detector run the policy needs.
POLICIES = {
    "field_only": {"uses_phrases": False},
    "field_cued_links": {"uses_phrases": False},
    "field_all_links": {"uses_phrases": False},
    "field_cued_links_phrases": {"uses_phrases": True},
    "everything": {"uses_phrases": True},
}


# Reads the labels file into {dataset_id: set of parent IDs (lowercase)}.
# Rows with an empty true_parents column are skipped; "none" means "no parents".
# Inputs: path — the CSV; only_sure — keep only rows labeled confidence = sure.
# Returns: dict dataset_id -> set of lowercase parent IDs.
def load_gold(path=GOLD_FILE, only_sure=False):
    gold = {}
    with open(path, encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            parents = row["true_parents"].strip()
            if not parents:
                continue
            if only_sure and row["confidence"].strip().lower() != "sure":
                continue
            values = [value.strip().lower() for value in parents.split(";")]
            gold[row["dataset_id"]] = {value for value in values if value and value != "none"}
    return gold


# Puts the labeled parent IDs through the same name resolver as the detector, so a dataset
# that was renamed (real case: ptx0/photo-concept-bucket -> bghira/photo-concept-bucket) is
# not counted as one wrong AND one missed parent. IDs that no longer resolve stay as written.
# Inputs: gold — from load_gold(); resolve — function name -> current ID or None.
# Returns: a new gold dict with current, lowercase IDs.
def normalize_gold(gold, resolve):
    normalized = {}
    for dataset_id, parents in gold.items():
        normalized[dataset_id] = {(resolve(parent) or parent).lower() for parent in parents}
    return normalized


# Decides if one candidate counts as a parent under a policy.
# Inputs: candidate — dict from extract_links(); policy — a key of POLICIES.
# Returns: True or False.
def keep_candidate(candidate, policy):
    methods = candidate["methods"]
    from_field = "source_field" in methods
    from_link = "hf_link" in methods
    from_phrase = "phrase" in methods
    if policy == "field_only":
        return from_field
    if policy == "field_cued_links":
        return from_field or (from_link and candidate["has_cue"])
    if policy == "field_all_links":
        return from_field or from_link
    if policy == "field_cued_links_phrases":
        return from_field or (from_link and candidate["has_cue"]) or from_phrase
    if policy == "everything":
        return True
    raise ValueError(f"Unknown policy: {policy}")


# Applies a policy to the detector's candidates.
# Inputs: candidates_by_dataset — {dataset_id: list of candidates}; policy — a key of POLICIES.
# Returns: {dataset_id: set of lowercase parent IDs}.
def predicted_parents(candidates_by_dataset, policy):
    return {
        dataset_id: {c["parent_id"].lower() for c in candidates if keep_candidate(c, policy)}
        for dataset_id, candidates in candidates_by_dataset.items()
    }


# Divides safely: returns 0.0 instead of crashing when the bottom number is 0.
def safe_divide(top, bottom):
    return top / bottom if bottom else 0.0


# Compares predictions with the labels.
# Inputs: gold — from load_gold(); predicted — from predicted_parents().
# Returns: dict with tp, fp, fn, precision, recall, f1, and false_alarm_datasets
#          (labeled "no parents" but the detector still named one).
def score(gold, predicted):
    tp = fp = fn = false_alarm_datasets = 0
    for dataset_id, true_parents in gold.items():
        found = predicted.get(dataset_id, set())
        tp += len(found & true_parents)
        fp += len(found - true_parents)
        fn += len(true_parents - found)
        if not true_parents and found:
            false_alarm_datasets += 1
    precision = safe_divide(tp, tp + fp)
    recall = safe_divide(tp, tp + fn)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": safe_divide(2 * precision * recall, precision + recall),
        "false_alarm_datasets": false_alarm_datasets,
        "no_parent_datasets": sum(1 for parents in gold.values() if not parents),
    }


# Lists every wrong (FP) and missed (FN) parent, for error analysis.
# Inputs: gold; predicted.
# Returns: (list of (dataset_id, parent) false positives, list of (dataset_id, parent) misses).
def list_errors(gold, predicted):
    wrong, missed = [], []
    for dataset_id, true_parents in sorted(gold.items()):
        found = predicted.get(dataset_id, set())
        wrong += [(dataset_id, parent) for parent in sorted(found - true_parents)]
        missed += [(dataset_id, parent) for parent in sorted(true_parents - found)]
    return wrong, missed


# Runs the real detector on the labeled datasets, twice: without and with the phrase signal.
# Inputs: dataset_ids — the labeled datasets.
# Returns: ({"structured": {id: candidates}, "with_phrases": {id: candidates}}, resolver).
def run_detector(dataset_ids):
    settings = load_settings()
    rules = load_lineage_rules()
    clean_dir = project_path(settings["paths"]["clean_dir"])
    table = (clean_dir / "datasets.parquet" / "*.parquet").as_posix()
    all_rows = duckdb.sql(
        "SELECT dataset_id, downloads, likely_not_a_dataset, source_datasets "
        f"FROM read_parquet('{table}')"
    ).fetchall()

    resolver = NameResolver(
        [row[0] for row in all_rows],
        client=HFClient(token=settings["hf_token"]),
        cache_path=project_path(NAME_CACHE),
    )
    # Same name index as in Step 5.3: real datasets + every ID the resolver already found.
    known = [(row[0], row[1]) for row in all_rows if not row[2]]
    known += [(found_id, 0) for found_id in resolver.cache.values() if found_id]
    name_index = build_name_index(known, rules)

    source_by_id = {row[0]: row[3] for row in all_rows}
    cards = read_cards(project_path(settings["paths"]["raw_dir"]) / "cards.jsonl", set(dataset_ids))

    results = {"structured": {}, "with_phrases": {}}
    for dataset_id in dataset_ids:
        source = source_by_id.get(dataset_id)
        args = (dataset_id, source, cards.get(dataset_id), resolver.resolve, rules)
        results["structured"][dataset_id] = extract_links(*args)
        results["with_phrases"][dataset_id] = extract_links(*args, name_index=name_index)
    return results, resolver


# Reads the README text of the wanted datasets from the raw cards file.
# Inputs: path — cards.jsonl; wanted — set of dataset IDs.
# Returns: {dataset_id: card_text}.
def read_cards(path, wanted):
    cards = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            if row["dataset_id"] in wanted:
                cards[row["dataset_id"]] = row["card_text"]
    return cards


# Prints one results table.
# Inputs: title — heading; gold — labels; detector — from run_detector().
# Returns: dict policy -> score.
def print_table(title, gold, detector):
    links = sum(len(parents) for parents in gold.values())
    print(f"\n{title}  ({len(gold)} datasets, {links} labeled parent links)")
    header = f"{'policy':<26}{'TP':>4}{'FP':>5}{'FN':>5}{'precision':>11}{'recall':>8}{'F1':>7}"
    print(header + "  false alarms")
    scores = {}
    for policy, info in POLICIES.items():
        candidates = detector["with_phrases" if info["uses_phrases"] else "structured"]
        result = score(gold, predicted_parents(candidates, policy))
        scores[policy] = result
        print(
            f"{policy:<26}{result['tp']:>4}{result['fp']:>5}{result['fn']:>5}"
            f"{result['precision']:>11.2f}{result['recall']:>8.2f}{result['f1']:>7.2f}"
            f"  {result['false_alarm_datasets']}/{result['no_parent_datasets']}"
        )
    return scores


# Runs the whole evaluation.
# Inputs: argv — optional command-line words (used by tests).
# Returns: 0.
def main(argv=None):
    parser = argparse.ArgumentParser(description="Grade the lineage detector against the labels.")
    parser.add_argument("--errors", action="store_true", help="List every wrong and missed parent")
    parser.add_argument("--policy", default="field_cued_links_phrases", choices=list(POLICIES))
    args = parser.parse_args(argv)

    gold_all = load_gold(project_path(GOLD_FILE))
    detector, resolver = run_detector(sorted(gold_all))
    gold_all = normalize_gold(gold_all, resolver.resolve)
    gold_sure = normalize_gold(load_gold(project_path(GOLD_FILE), only_sure=True), resolver.resolve)
    resolver.save()

    print_table("ALL labeled rows", gold_all, detector)
    print_table("Only rows labeled 'sure'", gold_sure, detector)
    print("\nLabels are AI-made (Claude); read these numbers as 'against AI-made labels'.")

    if args.errors:
        run = "with_phrases" if POLICIES[args.policy]["uses_phrases"] else "structured"
        candidates = detector[run]
        wrong, missed = list_errors(gold_all, predicted_parents(candidates, args.policy))
        print(f"\nErrors for policy {args.policy}:")
        for dataset_id, parent in wrong:
            print(f"  WRONG   {dataset_id} -> {parent}")
        for dataset_id, parent in missed:
            print(f"  MISSED  {dataset_id} -> {parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
