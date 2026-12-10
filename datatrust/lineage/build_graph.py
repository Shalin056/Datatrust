"""
build_graph.py — the Spark job that builds the lineage graph (the datasets' family tree):

  data/clean/datasets.parquet ─┐
                               ├─► extract parents (UDF) ─► one row per edge ─► data/output/
  data/raw/cards.jsonl ────────┘                                         lineage_edges.parquet

One row per edge child -> parent, with: how it was found (methods), the evidence line, whether a
"built from" word was there (has_cue), its strength (strong / weak, see edges.py), and whether the
parent is one of our collected datasets (parent_in_collection).

Runs fully OFFLINE: names are resolved from data/raw/name_resolutions.json, which
`python -m datatrust.lineage.refresh_names` fills first (unknown names are simply dropped).

Run (from the project folder, Docker Desktop open):
  docker compose run --rm pipeline python -m datatrust.lineage.build_graph

Imports / uses: datatrust/pipelines/spark_session.py, raw_cards.py, datatrust/lineage/
                extract_links.py, phrase_links.py, name_resolver.py, edges.py, datatrust/config.py
Used by: you (command line); Step 5.6 license conflicts reads lineage_edges.parquet
"""

import sys

from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, BooleanType, StringType, StructField, StructType

from datatrust.config import load_settings, project_path
from datatrust.lineage.edges import to_edge_rows
from datatrust.lineage.extract_links import extract_links, load_lineage_rules
from datatrust.lineage.name_resolver import NameResolver
from datatrust.lineage.phrase_links import build_name_index
from datatrust.pipelines.raw_cards import read_latest_cards
from datatrust.pipelines.spark_session import create_spark

NAME_CACHE = "data/raw/name_resolutions.json"

# The shape of what the UDF returns for one dataset: a list of edges.
EDGES_SCHEMA = ArrayType(StructType([
    StructField("parent_id", StringType()),
    StructField("methods", ArrayType(StringType())),
    StructField("has_cue", BooleanType()),
    StructField("strength", StringType()),
    StructField("evidence", StringType()),
]))


# Prepares everything the extractor needs, on the driver (the main Spark process):
# an OFFLINE name resolver (known IDs + cache file), the rules, and the phrase name index.
# Inputs: clean — the clean datasets DataFrame; cache_path — the name cache file.
# Returns: (resolver, rules, name_index).
def prepare_extractor(clean, cache_path):
    rows = clean.select("dataset_id", "downloads", "likely_not_a_dataset").collect()
    resolver = NameResolver([row["dataset_id"] for row in rows], client=None, cache_path=cache_path)
    rules = load_lineage_rules()
    # Same name index as in Steps 5.3 and 5.4: real datasets + every ID the resolver knows.
    known = [
        (row["dataset_id"], row["downloads"]) for row in rows if not row["likely_not_a_dataset"]
    ]
    known += [(found_id, 0) for found_id in resolver.cache.values() if found_id]
    return resolver, rules, build_name_index(known, rules)


# Runs the extractor on every documented dataset (as a UDF) and turns the result into edge rows.
# Inputs: clean — clean datasets DataFrame; cards — raw cards DataFrame;
#         resolver, rules, name_index — from prepare_extractor().
# Returns: DataFrame with one row per edge:
#          child_id, parent_id, methods, has_cue, strength, evidence.
def extract_edges(clean, cards, resolver, rules, name_index):
    # The resolver, rules and index are copied to Spark's workers together with this function.
    def edges_for(child_id, source_values, card_text):
        candidates = extract_links(
            child_id, source_values, card_text, resolver.resolve, rules, name_index=name_index
        )
        return to_edge_rows(candidates)

    edges_udf = F.udf(edges_for, EDGES_SCHEMA)
    documented = clean.filter("has_card").select("dataset_id", "source_datasets")
    texts = cards.filter(F.col("status") == "ok").select("dataset_id", "card_text")
    with_text = documented.join(texts, on="dataset_id", how="left")

    nested = with_text.select(
        F.col("dataset_id").alias("child_id"),
        edges_udf("dataset_id", "source_datasets", "card_text").alias("edges"),
    )
    # explode: one row per list item, so one row per edge (datasets with no edges disappear).
    return nested.select("child_id", F.explode("edges").alias("edge")).select("child_id", "edge.*")


# Adds parent_in_collection: is the parent one of the 5,000 datasets we collected?
# IDs are compared in lowercase, because HF IDs are case-insensitive.
# Inputs: edges — from extract_edges(); clean — the clean datasets DataFrame.
# Returns: edges with a True/False parent_in_collection column.
def add_collection_flag(edges, clean):
    collected = clean.select(F.lower("dataset_id").alias("parent_key")).distinct()
    collected = collected.withColumn("parent_in_collection", F.lit(True))
    joined = edges.withColumn("parent_key", F.lower("parent_id")).join(
        collected, on="parent_key", how="left"
    )
    return joined.withColumn(
        "parent_in_collection", F.coalesce("parent_in_collection", F.lit(False))
    ).drop("parent_key")


# Stops the job if the edges are not what we expect (data quality checks).
# Inputs: edges — the final edges DataFrame.
# Returns: nothing. Raises ValueError if a check fails.
def check_edges(edges):
    self_edges = edges.filter(F.lower("child_id") == F.lower("parent_id")).count()
    if self_edges:
        raise ValueError(f"{self_edges} edges point from a dataset to itself")
    duplicates = (
        edges.groupBy(F.lower("child_id"), F.lower("parent_id")).count().filter("count > 1").count()
    )
    if duplicates:
        raise ValueError(f"{duplicates} child -> parent pairs appear more than once")
    bad_strength = edges.filter(~F.col("strength").isin("strong", "weak")).count()
    if bad_strength:
        raise ValueError(f"{bad_strength} edges have an unknown strength")


# Prints a short summary of the graph.
# Inputs: edges — the written edges DataFrame.
# Returns: nothing.
def print_summary(edges):
    print("\n===== Edges by strength =====")
    edges.groupBy("strength").agg(
        F.count("*").alias("edges"), F.countDistinct("child_id").alias("children")
    ).orderBy("strength").show()
    print("===== Parent inside our 5,000 collected datasets? (strong edges) =====")
    edges.filter("strength = 'strong'").groupBy("parent_in_collection").count().show()
    print("===== Most-used parents (strong edges) =====")
    edges.filter("strength = 'strong'").groupBy("parent_id").count().orderBy(
        F.desc("count")
    ).show(10, truncate=False)


# Runs the whole graph job.
# Inputs: none (paths come from configs/settings.yaml).
# Returns: 0 if it worked, 1 if an input file is missing.
def main():
    settings = load_settings()
    clean_path = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet"
    cards_path = project_path(settings["paths"]["raw_dir"]) / "cards.jsonl"
    output_path = project_path(settings["paths"]["output_dir"]) / "lineage_edges.parquet"
    for path in (clean_path, cards_path):
        if not path.exists():
            print(f"Missing {path}. Run the earlier steps first.")
            return 1

    spark = create_spark("build_graph")
    clean = spark.read.parquet(str(clean_path))
    cards = read_latest_cards(spark, cards_path)  # newest row per dataset (audit H2)

    resolver, rules, name_index = prepare_extractor(clean, project_path(NAME_CACHE))
    edges = add_collection_flag(extract_edges(clean, cards, resolver, rules, name_index), clean)
    edges = edges.cache()
    check_edges(edges)

    edges.coalesce(1).write.mode("overwrite").parquet(str(output_path))
    print(f"\nWrote {edges.count()} edges to {output_path}")
    print_summary(spark.read.parquet(str(output_path)))
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
