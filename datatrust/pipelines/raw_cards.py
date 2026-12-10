"""
raw_cards.py — reads data/raw/cards.jsonl and keeps only the NEWEST row for each dataset.

Why: the card collector only ever adds lines to cards.jsonl. When a download ends in "error",
the next run tries again and adds a second line for the same dataset:

  a/x  error  2026-11-05T10:00:00+00:00   <- old try
  a/x  ok     2026-11-06T09:00:00+00:00   <- newer try: this is the one we want

Without this step, joins copy the dataset once per line and the cleaning job stops
("Expected 5000 rows but got 5001") — audit finding H2 in docs/code_audit.md.

How (Spark window function): split the rows into groups by dataset_id, sort each group newest
first, number the rows 1, 2, 3... inside each group with row_number(), and keep row 1.

An "error" row means "we could not find out", so it never replaces a real answer (ok / missing /
no_access) saved earlier; it is kept only when a dataset has nothing but errors. This matters since
Q2e, when changed cards are downloaded again and that new try can fail.

Imports / uses: pyspark, datatrust/pipelines/raw_schemas.py
Used by: datatrust/pipelines/clean_metadata.py, datatrust/lineage/build_graph.py,
         datatrust/checks/duplicates.py, tests/spark/test_raw_cards_spark.py
(inspect_raw.py reads the raw lines on purpose and does NOT use this.)
"""

from pyspark.sql import Window
from pyspark.sql import functions as F

from datatrust.pipelines.raw_schemas import CARDS_SCHEMA


# Keeps one row per dataset_id: the newest REAL answer.
# Order inside each dataset: non-error rows first; then newest fetched_at first (a date that
# cannot be read goes last); if two rows have the same time, an "ok" row wins.
# Inputs: cards — DataFrame with the CARDS_SCHEMA columns (may hold several rows per dataset).
# Returns: the same columns, exactly one row per dataset_id.
def keep_latest_cards(cards):
    newest_first = Window.partitionBy("dataset_id").orderBy(
        (F.col("status") != "error").desc_nulls_last(),
        # try_to_timestamp gives null for text that is not a date; to_timestamp would crash the
        # whole job, because Spark 4 is strict ("ANSI mode") by default.
        F.try_to_timestamp(F.col("fetched_at")).desc_nulls_last(),
        (F.col("status") == "ok").desc_nulls_last(),
    )
    return (
        cards.withColumn("row_number", F.row_number().over(newest_first))
        .filter(F.col("row_number") == 1)
        .drop("row_number")
    )


# Reads cards.jsonl with our hand-written schema and keeps the newest row per dataset.
# Inputs: spark — the SparkSession; cards_path — path to data/raw/cards.jsonl.
# Returns: DataFrame with the CARDS_SCHEMA columns, one row per dataset_id.
def read_latest_cards(spark, cards_path):
    return keep_latest_cards(spark.read.json(str(cards_path), schema=CARDS_SCHEMA))
