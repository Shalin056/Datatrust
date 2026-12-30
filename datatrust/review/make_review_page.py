"""
make_review_page.py — builds the page a PERSON uses to check a sample of our results by hand:

  30 lineage rows     "which datasets was this one built from?"   (from the AI-labeled gold set)
  30 pairs of cards   "is this the same card?"                    (from the near-duplicate job)

The review is BLIND: the page never contains the AI's label or the similarity score, so they cannot
influence the person. They go into a separate key file, frozen before the review starts:

  data/labels/lineage_gold.csv ────────┐
  data/output/card_duplicates.parquet ─┼─► data/output/human_review.html     (open this)
  data/raw/cards.jsonl ────────────────┘   data/labels/human_review_key.csv  (don't open it yet)

10 of the 30 pairs come from BELOW the near-duplicate limit. Without them every right answer would
be "same card", and a person could stop looking.

Run (Windows, no Docker):
  python -m datatrust.review.make_review_page

Imports / uses: datatrust/review/review_page.html (the page itself), datatrust/lineage/evaluate.py
                (read_cards), make_label_sample.py (STRATA), datatrust/config.py, duckdb
Used by: you (command line), tests/test_make_review_page.py
"""

import argparse
import csv
import json
import random
import sys
from pathlib import Path

import duckdb

from datatrust.config import load_settings, project_path
from datatrust.lineage.evaluate import GOLD_FILE, read_cards
from datatrust.lineage.make_label_sample import STRATA

TEMPLATE_FILE = Path(__file__).with_name("review_page.html")
# This text in the template is replaced by the review items.
DATA_MARK = "/*REVIEW_ITEMS*/[]"
KEY_FILE = "data/labels/human_review_key.csv"
PAGE_NAME = "human_review.html"
KEY_COLUMNS = ["item", "kind", "dataset_a", "dataset_b", "hidden_answer", "hidden_detail"]

LINEAGE_ROWS = 30
NEAR_DUPLICATE_PAIRS = 20
SIMILAR_PAIRS = 10
# A fixed seed makes the random choice repeatable: same data + same seed = same sample.
SEED = 42


# Reads the labels file.
# Inputs: path — lineage_gold.csv.
# Returns: list of dicts, one per labeled dataset (rows without a label are skipped).
def read_gold_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return [row for row in csv.DictReader(file) if row["true_parents"].strip()]


# Picks lineage rows evenly from the four groups (strata) of the gold set, so easy and hard
# cases are both checked: one from each group in turn, until there are enough.
# Inputs: rows — from read_gold_rows(); count — how many; chooser — a random.Random.
# Returns: list of rows (fewer than count if there are not enough).
def pick_lineage_rows(rows, count, chooser):
    groups = []
    for stratum in STRATA:
        members = [row for row in rows if row["stratum"] == stratum]
        chooser.shuffle(members)
        groups.append(members)
    picked = []
    while len(picked) < count and any(groups):
        for members in groups:
            if members and len(picked) < count:
                picked.append(members.pop())
    return picked


# Reads the pairs found by the near-duplicate job.
# Inputs: parquet_glob — path pattern of card_duplicates.parquet.
# Returns: list of dicts with dataset_a, dataset_b, jaccard, is_near_duplicate (fixed order).
def read_pairs(parquet_glob):
    result = duckdb.sql(
        "SELECT dataset_a, dataset_b, jaccard, is_near_duplicate FROM read_parquet(?) "
        "ORDER BY dataset_a, dataset_b",
        params=[parquet_glob],
    )
    return [dict(zip(result.columns, row, strict=True)) for row in result.fetchall()]


# Picks pairs at random, using each dataset at most once. Otherwise one family of 10 copies
# (45 pairs!) could fill the sample, and the person would judge the same card again and again.
# Inputs: pairs — from read_pairs(); near_count, similar_count — how many of each kind;
#         chooser — a random.Random.
# Returns: list of pairs, near-duplicates first.
def pick_pairs(pairs, near_count, similar_count, chooser):
    shuffled = list(pairs)
    chooser.shuffle(shuffled)
    used = set()
    picked = []
    for is_near, count in ((True, near_count), (False, similar_count)):
        left = count
        for pair in shuffled:
            names = {pair["dataset_a"], pair["dataset_b"]}
            if left and pair["is_near_duplicate"] == is_near and not names & used:
                picked.append(pair)
                used |= names
                left -= 1
    return picked


# Builds the two sides of the review: what the person sees, and the hidden answers.
# Items are shuffled, so their order gives nothing away.
# Inputs: lineage_rows, pairs — the picked samples; cards — {dataset_id: card text};
#         chooser — a random.Random.
# Returns: (items for the page, rows for the key file).
def build_review(lineage_rows, pairs, cards, chooser):
    lineage_rows, pairs = list(lineage_rows), list(pairs)
    chooser.shuffle(lineage_rows)
    chooser.shuffle(pairs)
    items, key = [], []

    for number, row in enumerate(lineage_rows, start=1):
        name = row["dataset_id"]
        item = {"item": f"L{number:02}", "kind": "lineage", "dataset_a": name, "dataset_b": ""}
        items.append(dict(item, card_a=cards.get(name) or "", card_b=""))
        key.append(dict(item, hidden_answer=row["true_parents"], hidden_detail=row["confidence"]))

    for number, pair in enumerate(pairs, start=1):
        a, b = pair["dataset_a"], pair["dataset_b"]
        item = {"item": f"D{number:02}", "kind": "duplicate", "dataset_a": a, "dataset_b": b}
        items.append(dict(item, card_a=cards.get(a) or "", card_b=cards.get(b) or ""))
        answer = "same" if pair["is_near_duplicate"] else "different"
        key.append(dict(item, hidden_answer=answer, hidden_detail=f"{pair['jaccard']:.4f}"))
    return items, key


# Puts the items into the page template.
# Card texts are written by strangers. "<" is escaped, so a card containing "</script>" cannot
# end our script early and run its own code.
# Inputs: items — from build_review(); template — text of review_page.html.
# Returns: the finished HTML text.
def render_page(items, template):
    if template.count(DATA_MARK) != 1:
        raise ValueError(f"The page template must contain {DATA_MARK} exactly once")
    return template.replace(DATA_MARK, json.dumps(items).replace("<", "\\u003c"))


# Writes the hidden answers.
# Inputs: key — from build_review(); path — output CSV.
# Returns: nothing.
def write_key(key, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=KEY_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(key)


# Builds the review page and the key file.
# Inputs: argv — optional command-line words (used by tests).
# Returns: 0 if it worked, 1 if an input is missing or a review already exists.
def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the page for checking results by hand.")
    parser.add_argument("--force", action="store_true", help="Replace an existing review")
    args = parser.parse_args(argv)

    settings = load_settings()
    output_dir = project_path(settings["paths"]["output_dir"])
    gold_path = project_path(GOLD_FILE)
    pairs_path = output_dir / "card_duplicates.parquet"
    cards_path = project_path(settings["paths"]["raw_dir"]) / "cards.jsonl"
    key_path = project_path(KEY_FILE)
    for path in (gold_path, pairs_path, cards_path):
        if not path.exists():
            print(f"Missing {path}. Run the earlier steps first.")
            return 1
    if key_path.exists() and not args.force:
        print(f"{key_path} already exists, so a review was already prepared. A new sample would "
              "not match answers given for the old one. Use --force only to start over.")
        return 1

    chooser = random.Random(SEED)
    lineage_rows = pick_lineage_rows(read_gold_rows(gold_path), LINEAGE_ROWS, chooser)
    pairs = pick_pairs(read_pairs((pairs_path / "*.parquet").as_posix()),
                       NEAR_DUPLICATE_PAIRS, SIMILAR_PAIRS, chooser)
    wanted = {row["dataset_id"] for row in lineage_rows}
    wanted |= {pair[side] for pair in pairs for side in ("dataset_a", "dataset_b")}
    items, key = build_review(lineage_rows, pairs, read_cards(cards_path, wanted), chooser)

    page = render_page(items, TEMPLATE_FILE.read_text(encoding="utf-8"))
    page_path = output_dir / PAGE_NAME
    page_path.write_text(page, encoding="utf-8", newline="\n")
    write_key(key, key_path)
    print(f"Review page: {page_path}  ({len(lineage_rows)} lineage rows, {len(pairs)} pairs)")
    print(f"Hidden answers: {key_path}  (don't open it before you finish)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
