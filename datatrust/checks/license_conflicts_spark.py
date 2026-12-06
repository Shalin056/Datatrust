"""
license_conflicts_spark.py — Step 5.6b: the SAME license-conflict check as license_conflicts.py,
written in Spark, for Spark practice. Both must give exactly the same answer (main() compares them).

  data/output/lineage_edges.parquet ─┐
                                     ├─► 2 broadcast joins ─► join with rules table ─► status
  data/clean/datasets.parquet ───────┘   (child + parent)     (broadcast)              column

Spark ideas practiced here:
  - BROADCAST JOIN: the small table is copied to every worker, so the big table never has to be
    shuffled (moved around) — the usual trick when one side of a join is small.
  - RULES AS DATA, NOT A UDF: the rules become a tiny DataFrame that we join, instead of calling a
    Python function per row. Spark can then optimize everything (no Python round trip per row).
  - when / otherwise: Spark's "if / elif / else" for a column.
  - explain(): shows the plan Spark will run (look for "BroadcastHashJoin").
  - exceptAll: rows in one DataFrame that are not in another — used to compare with DuckDB.

Run (from the project folder, Docker Desktop open; run the DuckDB version first to compare):
  docker compose run --rm pipeline python -m datatrust.checks.license_conflicts_spark
  docker compose run --rm pipeline python -m datatrust.checks.license_conflicts_spark --explain

Imports / uses: pyspark, datatrust/checks/license_conflicts.py (load_conflict_rules),
                datatrust/pipelines/spark_session.py, datatrust/config.py,
                data/output/lineage_edges.parquet (5.5), data/clean/datasets.parquet (4.5)
Used by: you (command line), tests/spark/test_license_conflicts_spark.py; the Spark trust score
         job (Step 6) can reuse join_licenses() and add_status()
"""

import argparse
import sys

from pyspark.sql import functions as F

from datatrust.checks.license_conflicts import OUTPUT_NAME as DUCKDB_OUTPUT_NAME
from datatrust.checks.license_conflicts import load_conflict_rules
from datatrust.config import load_settings, project_path
from datatrust.pipelines.spark_session import create_spark

OUTPUT_NAME = "license_conflicts_spark.parquet"

# Same columns, same order as the DuckDB output, so the two can be compared row by row.
COLUMNS = [
    "child_id", "parent_id", "strength", "parent_in_collection", "child_category",
    "child_license_ids", "parent_category", "parent_license_ids", "status", "reason", "evidence",
]
STATUSES = ["conflict", "ok", "parent_unknown", "child_unknown"]


# Turns the rules (from load_conflict_rules) into a small DataFrame:
# one row per (parent category, child category) pair that CONFLICTS, with its reason.
# Inputs: spark — the SparkSession; rules — dict from load_conflict_rules().
# Returns: DataFrame with columns parent_category, child_category, reason.
def rules_to_dataframe(spark, rules):
    rows = [
        (parent, child, rule["reason"])
        for parent, rule in sorted(rules["conflicts"].items())
        for child in sorted(rule["child_categories"])
    ]
    # The schema written as a short text ("DDL string") instead of StructType(...).
    schema = "parent_category STRING, child_category STRING, reason STRING"
    return spark.createDataFrame(rows, schema)


# Picks the license columns of the clean table and renames them for one side of the join.
# Inputs: clean — clean datasets DataFrame; side — "child" or "parent".
# Returns: DataFrame with <side>_key (lowercase ID), <side>_category, <side>_license_ids.
def licenses_for(clean, side):
    return clean.select(
        F.lower("dataset_id").alias(f"{side}_key"),
        F.col("license_category").alias(f"{side}_category"),
        F.col("license_ids").alias(f"{side}_license_ids"),
    )


# Adds the child's and the parent's license to every edge, with two BROADCAST joins.
# IDs are compared in lowercase (HF IDs are case-insensitive), as in the DuckDB version.
# Inputs: edges — lineage edges DataFrame; clean — clean datasets DataFrame.
# Returns: edges + child_category, child_license_ids, parent_category, parent_license_ids.
def join_licenses(edges, clean):
    keyed = edges.withColumn("child_key", F.lower("child_id")).withColumn(
        "parent_key", F.lower("parent_id")
    )
    # inner join for the child (every child is one of our datasets);
    # left join for the parent (it may be outside our collection -> its columns become null).
    return (
        keyed.join(F.broadcast(licenses_for(clean, "child")), on="child_key", how="inner")
        .join(F.broadcast(licenses_for(clean, "parent")), on="parent_key", how="left")
        .drop("child_key", "parent_key")
    )


# Gives every edge its status and reason — the Spark version of check_edge().
# Inputs: joined — from join_licenses(); rules_df — from rules_to_dataframe();
#         unknown_categories — set of categories that cannot be checked.
# Returns: DataFrame with the COLUMNS above.
def add_status(joined, rules_df, unknown_categories):
    unknown = sorted(unknown_categories)
    # A left join with the rules: a pair that is in the rules table gets its reason, others null.
    with_rule = joined.join(
        F.broadcast(rules_df), on=["parent_category", "child_category"], how="left"
    )
    parent_unknown = F.col("parent_category").isNull() | F.col("parent_category").isin(unknown)
    child_unknown = F.col("child_category").isNull() | F.col("child_category").isin(unknown)
    # Same order as check_edge(): parent first, then child, then the rules.
    status = (
        F.when(parent_unknown, "parent_unknown")
        .when(child_unknown, "child_unknown")
        .when(F.col("reason").isNotNull(), "conflict")
        .otherwise("ok")
    )
    result = with_rule.withColumn("status", status)
    # Keep the reason only for real conflicts (when() without otherwise() gives null).
    result = result.withColumn("reason", F.when(F.col("status") == "conflict", F.col("reason")))
    return result.select(COLUMNS)


# Stops the job if the result is wrong (data quality checks).
# Inputs: result — from add_status(); edge_count — how many edges went in.
# Returns: nothing. Raises ValueError if a check fails.
def check_results(result, edge_count):
    # A join can silently LOSE rows (inner join, no match) or DUPLICATE them (key twice).
    if result.count() != edge_count:
        raise ValueError(f"{edge_count} edges went in but {result.count()} came out")
    bad_status = result.filter(~F.col("status").isin(STATUSES)).count()
    if bad_status:
        raise ValueError(f"{bad_status} edges have an unknown status")
    no_reason = result.filter((F.col("status") == "conflict") & F.col("reason").isNull()).count()
    if no_reason:
        raise ValueError(f"{no_reason} conflicts have no reason")


# Compares the Spark result with the DuckDB result (Step 5.6) — they must be identical.
# Inputs: result — from add_status(); other — the DuckDB output read as a DataFrame.
# Returns: (rows only in Spark, rows only in DuckDB). (0, 0) means the same answer.
def compare_results(result, other):
    other = other.select(COLUMNS)
    # exceptAll keeps duplicates, so it also catches a row that appears twice on one side.
    return result.exceptAll(other).count(), other.exceptAll(result).count()


# Prints counts by strength and status, and every conflict on a strong edge.
# Inputs: result — the written result DataFrame.
# Returns: nothing.
def print_summary(result):
    print("\n===== Edges by strength and status =====")
    result.groupBy("strength", "status").count().orderBy("strength", "status").show()
    print("===== Conflicts on STRONG edges =====")
    strong = result.filter("strength = 'strong' AND status = 'conflict'")
    strong.select(
        "child_id",
        F.array_join("child_license_ids", ", ").alias("child_licenses"),
        "parent_id",
        F.array_join("parent_license_ids", ", ").alias("parent_licenses"),
    ).orderBy("child_id", "parent_id").show(50, truncate=False)


# Runs the Spark license-conflict job.
# Inputs: none (paths from configs/settings.yaml; --explain prints Spark's plan).
# Returns: 0 if it worked (and matches DuckDB, if that output exists); 1 otherwise.
def main():
    parser = argparse.ArgumentParser(description="License conflicts, Spark version.")
    parser.add_argument("--explain", action="store_true", help="print Spark's physical plan")
    args = parser.parse_args()

    settings = load_settings()
    output_dir = project_path(settings["paths"]["output_dir"])
    edges_path = output_dir / "lineage_edges.parquet"
    clean_path = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet"
    for path in (edges_path, clean_path):
        if not path.exists():
            print(f"Missing {path}. Run the earlier steps first (4.5 and 5.5).")
            return 1

    spark = create_spark("license_conflicts_spark")
    edges = spark.read.parquet(str(edges_path))
    clean = spark.read.parquet(str(clean_path))
    rules = load_conflict_rules()

    result = add_status(
        join_licenses(edges, clean), rules_to_dataframe(spark, rules), rules["unknown_categories"]
    ).cache()
    if args.explain:
        result.explain()
    check_results(result, edges.count())

    output_path = output_dir / OUTPUT_NAME
    result.coalesce(1).write.mode("overwrite").parquet(str(output_path))
    print(f"\nChecked {result.count()} edges -> {output_path}")
    print_summary(spark.read.parquet(str(output_path)))

    exit_code = 0
    duckdb_path = output_dir / DUCKDB_OUTPUT_NAME
    if duckdb_path.exists():
        only_spark, only_duckdb = compare_results(result, spark.read.parquet(str(duckdb_path)))
        print(f"Compared with DuckDB: {only_spark} rows only in Spark, "
              f"{only_duckdb} only in DuckDB")
        if only_spark or only_duckdb:
            print("The two versions DISAGREE — investigate before trusting either.")
            exit_code = 1
        else:
            print("Same answer as the DuckDB version.")
    else:
        print(f"No {duckdb_path.name} to compare with (run Step 5.6 first).")

    print("\nThese are simplified, automatic readings of licenses — not legal advice.")
    spark.stop()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
