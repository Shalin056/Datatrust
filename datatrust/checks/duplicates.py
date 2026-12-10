"""
duplicates.py — Step 5.7b: the Spark job that finds near-duplicate dataset CARDS with MinHash LSH.

  cards.jsonl ─► clean text ─► words ─► 5-word shingles ─► drop template shingles
   (+ clean     (regexp_       (regexp_   (NGram)            (explode + groupBy +
    table)       replace)       extract_all)                  left_anti join)
                                                                      │
  card_duplicates.parquet ◄─ exact Jaccard ◄─ approxSimilarityJoin ◄─ HashingTF ─► MinHashLSH
                             (array_intersect)  (only "same bucket" pairs)

Why MinHash LSH: comparing every card with every other is n*(n-1)/2 pairs (3.3 million for our
2,564 comparable cards; 5 billion for 100,000). MinHash gives each card a few short "fingerprints";
cards that share a fingerprint land in the same bucket, and only those pairs are compared.
--check-recall also finds the EXACT answer another way (an inverted index: a self-join on shingles)
and reports how many true pairs LSH missed.

Cleaning uses Spark's own functions with the SAME patterns as card_text.py (the plain-Python
reference) — no Python UDF — and the Spark tests check both give the same words and shingles.

Run (from the project folder, Docker Desktop open):
  docker compose run --rm pipeline python -m datatrust.checks.duplicates
  docker compose run --rm pipeline python -m datatrust.checks.duplicates --check-recall

Imports / uses: pyspark (sql + ml), datatrust/checks/card_text.py, datatrust/pipelines/
                spark_session.py, raw_cards.py, datatrust/config.py,
                data/raw/cards.jsonl (Step 3), data/clean/datasets.parquet (Step 4.5)
Used by: you (command line), tests/spark/test_duplicates_spark.py; Step 5.7c reads the output
"""

import argparse
import sys

from pyspark.ml.feature import HashingTF, MinHashLSH, NGram
from pyspark.sql import functions as F

from datatrust.checks.card_text import CLEAN_PATTERNS, WORD_PATTERN_JAVA, load_duplicate_rules
from datatrust.config import load_settings, project_path
from datatrust.pipelines.raw_cards import read_latest_cards
from datatrust.pipelines.spark_session import create_spark

OUTPUT_NAME = "card_duplicates.parquet"

# HashingTF turns each shingle into a number from 0 to NUM_FEATURES - 1. Two different shingles can
# get the same number (a "collision"); with ~2 million shingles, 2**24 (16.7 million) slots keeps
# collisions rare. The final Jaccard is computed on the real shingles, so collisions cannot
# change it.
NUM_FEATURES = 2 ** 24

# approxSimilarityJoin keeps pairs with distance STRICTLY below its threshold, and its distance is
# measured on the hashed numbers (collisions can move it a little). So we ask for slightly more and
# filter on the exact Jaccard afterwards.
LSH_MARGIN = 0.05


# Reads the cards that were fetched OK, with the author from the clean table.
# Inputs: spark; cards_path — data/raw/cards.jsonl; clean_path — data/clean/datasets.parquet.
# Returns: DataFrame dataset_id, author, card_text.
def read_cards(spark, cards_path, clean_path):
    # Newest row per dataset first (audit H2), THEN keep the ok ones: an old "ok" row must not
    # come back when the newest try says the card is gone.
    cards = read_latest_cards(spark, cards_path).filter(F.col("status") == "ok")
    authors = spark.read.parquet(str(clean_path)).select("dataset_id", "author")
    return cards.join(authors, on="dataset_id", how="inner").select(
        "dataset_id", "author", "card_text"
    )


# Cleans each card and splits it into words — Spark's version of clean_for_compare() + words_of().
# Inputs: cards — DataFrame with card_text.
# Returns: the same DataFrame + a "words" column (array of strings); card_text is dropped.
def add_words(cards):
    text = F.coalesce(F.col("card_text"), F.lit(""))
    for _name, pattern in CLEAN_PATTERNS:
        text = F.regexp_replace(text, pattern, " ")
    # Index 0 = the whole match, so every word found is returned, in order.
    words = F.regexp_extract_all(F.lower(text), F.lit(WORD_PATTERN_JAVA), 0)
    return cards.withColumn("words", words).drop("card_text")


# Makes the 5-word shingles with Spark ML's NGram — Spark's version of shingles().
# Inputs: with_words — from add_words(); size — words per shingle.
# Returns: DataFrame + "shingles" (unique, sorted array); "words" is dropped.
def add_shingles(with_words, size):
    ngram = NGram(n=size, inputCol="words", outputCol="ngrams")
    shingled = ngram.transform(with_words)
    # NGram keeps repeats and order; make it a sorted set like the Python reference.
    return shingled.withColumn("shingles", F.array_sort(F.array_distinct("ngrams"))).drop(
        "words", "ngrams"
    )


# Removes template text: shingles found in more than boilerplate_card_share of the cards.
# Cards shorter than min_shingles (before or after removal) are dropped — too short to compare.
# Inputs: shingled — from add_shingles(); rules — from load_duplicate_rules().
# Returns: (cards DataFrame dataset_id, author, shingles; boilerplate DataFrame shingle, cards).
def remove_boilerplate(shingled, rules):
    comparable = shingled.filter(F.size("shingles") >= rules["min_shingles"]).cache()
    limit = rules["boilerplate_card_share"] * comparable.count()

    # One row per (card, shingle). Each card's shingles are unique, so count = number of cards.
    exploded = comparable.select("dataset_id", F.explode("shingles").alias("shingle"))
    boilerplate = (
        exploded.groupBy("shingle").agg(F.count("*").alias("cards")).filter(F.col("cards") > limit)
    ).cache()

    # left_anti join = "keep the rows that have NO match": every shingle that is not boilerplate.
    kept = exploded.join(F.broadcast(boilerplate), on="shingle", how="left_anti")
    regrouped = kept.groupBy("dataset_id").agg(
        F.array_sort(F.collect_list("shingle")).alias("shingles")
    )
    cards = (
        comparable.select("dataset_id", "author")
        .join(regrouped, on="dataset_id", how="inner")
        .filter(F.size("shingles") >= rules["min_shingles"])
    )
    return cards, boilerplate


# Adds the exact Jaccard similarity of each pair, keeps pairs >= keep_jaccard, and names them.
# Inputs: pairs — DataFrame with dataset_a, dataset_b, author_a, author_b, shingles_a, shingles_b;
#         rules — from load_duplicate_rules().
# Returns: DataFrame of the final pair columns (see the select below).
def add_exact_jaccard(pairs, rules):
    shared = F.size(F.array_intersect("shingles_a", "shingles_b"))
    union = F.size(F.array_union("shingles_a", "shingles_b"))
    scored = pairs.withColumn("shared_shingles", shared).withColumn(
        "jaccard", F.col("shared_shingles") / union
    )
    return scored.filter(F.col("jaccard") >= rules["keep_jaccard"]).select(
        "dataset_a",
        "dataset_b",
        "author_a",
        "author_b",
        (F.lower("author_a") == F.lower("author_b")).alias("same_author"),
        "shared_shingles",
        "jaccard",
        (F.col("jaccard") >= rules["duplicate_jaccard"]).alias("is_near_duplicate"),
    )


# Finds similar pairs with MinHash LSH.
# Inputs: cards — from remove_boilerplate(); rules — from load_duplicate_rules().
# Returns: DataFrame of pairs (dataset_a < dataset_b), from add_exact_jaccard().
def find_pairs(cards, rules):
    # Shingles -> a sparse 0/1 vector (which of the 16.7 million slots are "on").
    hashing = HashingTF(
        inputCol="shingles", outputCol="features", numFeatures=NUM_FEATURES, binary=True
    )
    featurized = hashing.transform(cards).cache()

    # fit() picks num_hash_tables random hash functions (fixed by the seed).
    lsh = MinHashLSH(
        inputCol="features",
        outputCol="hashes",
        numHashTables=rules["num_hash_tables"],
        seed=rules["seed"],
    )
    model = lsh.fit(featurized)

    # Joining the table with ITSELF: every card is compared only with cards in a shared bucket.
    # Distance = 1 - Jaccard, so "Jaccard >= 0.5" means "distance <= 0.5".
    threshold = 1 - rules["keep_jaccard"] + LSH_MARGIN
    joined = model.approxSimilarityJoin(featurized, featurized, threshold, distCol="lsh_distance")
    # The self-join returns (a, a), (a, b) and (b, a): keep each pair once.
    pairs = joined.filter(F.col("datasetA.dataset_id") < F.col("datasetB.dataset_id")).select(
        F.col("datasetA.dataset_id").alias("dataset_a"),
        F.col("datasetB.dataset_id").alias("dataset_b"),
        F.col("datasetA.author").alias("author_a"),
        F.col("datasetB.author").alias("author_b"),
        F.col("datasetA.shingles").alias("shingles_a"),
        F.col("datasetB.shingles").alias("shingles_b"),
    )
    return add_exact_jaccard(pairs, rules)


# Finds the EXACT answer without LSH, with an "inverted index": cards are paired only through a
# shingle they share (a self-join on the exploded shingles), then shared shingles are counted.
# Used to measure how many pairs LSH missed (--check-recall).
# Inputs: cards — from remove_boilerplate(); rules — from load_duplicate_rules().
# Returns: DataFrame dataset_a, dataset_b, jaccard (pairs with jaccard >= keep_jaccard).
def exact_pairs(cards, rules):
    exploded = cards.select(
        "dataset_id", F.size("shingles").alias("total"), F.explode("shingles").alias("shingle")
    )
    a, b = exploded.alias("a"), exploded.alias("b")
    same_shingle = F.col("a.shingle") == F.col("b.shingle")
    matches = a.join(b, same_shingle & (F.col("a.dataset_id") < F.col("b.dataset_id")))
    counted = matches.groupBy(
        F.col("a.dataset_id").alias("dataset_a"),
        F.col("b.dataset_id").alias("dataset_b"),
        F.col("a.total").alias("total_a"),
        F.col("b.total").alias("total_b"),
    ).agg(F.count("*").alias("shared"))
    # |A union B| = |A| + |B| - |A and B|
    jaccard = F.col("shared") / (F.col("total_a") + F.col("total_b") - F.col("shared"))
    return counted.select("dataset_a", "dataset_b", jaccard.alias("jaccard")).filter(
        F.col("jaccard") >= rules["keep_jaccard"]
    )


# Compares LSH pairs with the exact pairs.
# Inputs: lsh_pairs — from find_pairs(); exact — from exact_pairs().
# Returns: dict with exact, found, missed, recall, and the missed pairs (a DataFrame).
def measure_recall(lsh_pairs, exact):
    keys = ["dataset_a", "dataset_b"]
    missed = exact.join(lsh_pairs.select(keys), on=keys, how="left_anti")
    total, missed_count = exact.count(), missed.count()
    return {
        "exact": total,
        "found": total - missed_count,
        "missed": missed_count,
        "recall": (total - missed_count) / total if total else 1.0,
        "missed_pairs": missed,
    }


# Stops the job if the pairs are wrong (data quality checks).
# Inputs: pairs — from find_pairs(); rules — from load_duplicate_rules().
# Returns: nothing. Raises ValueError if a check fails.
def check_pairs(pairs, rules):
    bad_order = pairs.filter(F.col("dataset_a") >= F.col("dataset_b")).count()
    if bad_order:
        raise ValueError(f"{bad_order} pairs are not in a < b order (self-pairs or repeats)")
    repeats = pairs.groupBy("dataset_a", "dataset_b").count().filter("count > 1").count()
    if repeats:
        raise ValueError(f"{repeats} pairs appear more than once")
    out_of_range = pairs.filter(
        (F.col("jaccard") < rules["keep_jaccard"]) | (F.col("jaccard") > 1)
    ).count()
    if out_of_range:
        raise ValueError(f"{out_of_range} pairs have a Jaccard outside [keep_jaccard, 1]")


# Prints what the job found.
# Inputs: pairs — the written pairs; card_count — cards compared; boilerplate — template shingles.
# Returns: nothing.
def print_summary(pairs, card_count, boilerplate):
    print(f"\nCards compared: {card_count}. Template shingles ignored: {boilerplate.count()}")
    print("Most common template shingles:")
    boilerplate.orderBy(F.desc("cards")).show(5, truncate=False)

    print("===== Pairs by kind =====")
    pairs.groupBy("is_near_duplicate", "same_author").count().orderBy(
        F.desc("is_near_duplicate"), "same_author"
    ).show()
    print("===== Near-duplicates by DIFFERENT authors (highest first) =====")
    pairs.filter("is_near_duplicate AND NOT same_author").select(
        "dataset_a", "dataset_b", F.round("jaccard", 2).alias("jaccard")
    ).orderBy(F.desc("jaccard"), "dataset_a").show(20, truncate=False)


# Runs the near-duplicate job.
# Inputs: none (paths from configs/settings.yaml; --check-recall compares with the exact answer).
# Returns: 0 if it worked, 1 if an input is missing.
def main():
    parser = argparse.ArgumentParser(description="Near-duplicate dataset cards with MinHash LSH.")
    parser.add_argument("--check-recall", action="store_true", help="compare with exact pairs")
    args = parser.parse_args()

    settings = load_settings()
    cards_path = project_path(settings["paths"]["raw_dir"]) / "cards.jsonl"
    clean_path = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet"
    for path in (cards_path, clean_path):
        if not path.exists():
            print(f"Missing {path}. Run the earlier steps first (3 and 4.5).")
            return 1

    rules = load_duplicate_rules()
    spark = create_spark("duplicates")
    with_words = add_words(read_cards(spark, cards_path, clean_path))
    shingled = add_shingles(with_words, rules["shingle_words"])
    cards, boilerplate = remove_boilerplate(shingled, rules)
    cards = cards.cache()

    pairs = find_pairs(cards, rules).cache()
    check_pairs(pairs, rules)
    output_path = project_path(settings["paths"]["output_dir"]) / OUTPUT_NAME
    pairs.coalesce(1).write.mode("overwrite").parquet(str(output_path))
    print(f"\nWrote {pairs.count()} similar pairs (Jaccard >= {rules['keep_jaccard']}) "
          f"to {output_path}")
    print_summary(spark.read.parquet(str(output_path)), cards.count(), boilerplate)

    if args.check_recall:
        result = measure_recall(pairs, exact_pairs(cards, rules))
        print(f"Recall check: exact pairs {result['exact']}, found by LSH {result['found']}, "
              f"missed {result['missed']} -> recall {result['recall']:.3f}")
        result["missed_pairs"].orderBy(F.desc("jaccard")).show(10, truncate=False)

    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
