"""
test_license_conflicts_spark.py — checks that the Spark license-conflict job (Step 5.6b) gives
EXACTLY the same answers as the plain-Python rules (check_edge) and the DuckDB job (Step 5.6).

Run inside Docker (PySpark lives only there):
  docker compose run --rm pipeline pytest tests/spark -v
On Windows this file is skipped automatically.

Imports / uses: datatrust/checks/license_conflicts_spark.py, datatrust/checks/license_conflicts.py,
                datatrust/pipelines/normalize_license.py, datatrust/pipelines/spark_session.py,
                pyspark
Used by: pytest
"""

import pytest

pytest.importorskip("pyspark")

from datatrust.checks.license_conflicts import (  # noqa: E402
    check_all,
    check_edge,
    load_conflict_rules,
    write_results,
)
from datatrust.checks.license_conflicts_spark import (  # noqa: E402
    add_status,
    check_results,
    compare_results,
    join_licenses,
    rules_to_dataframe,
)
from datatrust.pipelines.normalize_license import CATEGORY_ORDER  # noqa: E402
from datatrust.pipelines.spark_session import create_spark  # noqa: E402

CLEAN_SCHEMA = "dataset_id STRING, license_category STRING, license_ids ARRAY<STRING>"
EDGES_SCHEMA = (
    "child_id STRING, parent_id STRING, strength STRING, parent_in_collection BOOLEAN, "
    "evidence STRING"
)


# One Spark session shared by every test in this file.
@pytest.fixture(scope="module")
def spark():
    session = create_spark("tests")
    yield session
    session.stop()


# The real rules file.
@pytest.fixture(scope="module")
def rules():
    return load_conflict_rules()


# Runs the whole Spark check on small DataFrames.
# Inputs: spark, rules; clean_rows, edge_rows — lists of tuples (schemas above).
# Returns: the result DataFrame.
def run_check(spark, rules, clean_rows, edge_rows):
    clean = spark.createDataFrame(clean_rows, CLEAN_SCHEMA)
    edges = spark.createDataFrame(edge_rows, EDGES_SCHEMA)
    return add_status(
        join_licenses(edges, clean), rules_to_dataframe(spark, rules), rules["unknown_categories"]
    )


def test_rules_dataframe_has_one_row_per_conflicting_pair(spark, rules):
    rows = rules_to_dataframe(spark, rules).collect()
    expected = sum(len(rule["child_categories"]) for rule in rules["conflicts"].values())
    assert len(rows) == expected
    assert all(row["reason"] for row in rows)


# The big one: EVERY parent category (plus "outside parent") x EVERY child category.
# Spark must agree with check_edge() on all of them — two engines, one set of rules.
def test_spark_agrees_with_python_on_every_pair(spark, rules):
    clean_rows = [(f"child/{c}", c, [c]) for c in CATEGORY_ORDER]
    clean_rows += [(f"parent/{c}", c, [c]) for c in CATEGORY_ORDER]
    parents = [f"parent/{c}" for c in CATEGORY_ORDER] + ["outside/x"]
    edge_rows = [
        (f"child/{child}", parent, "strong", parent != "outside/x", "e")
        for child in CATEGORY_ORDER
        for parent in parents
    ]
    result = run_check(spark, rules, clean_rows, edge_rows)
    check_results(result, len(edge_rows))

    for row in result.collect():
        expected = check_edge(row["parent_category"], row["child_category"], rules)
        assert (row["status"], row["reason"]) == expected, (row["child_id"], row["parent_id"])


def test_ids_match_ignoring_case(spark, rules):
    result = run_check(
        spark,
        rules,
        [("Kid/A", "permissive", ["mit"]), ("mom/nc", "non_commercial", ["cc-by-nc-4.0"])],
        [("kid/a", "MOM/NC", "strong", True, "e")],
    )
    row = result.collect()[0]
    assert row["status"] == "conflict"
    assert row["parent_license_ids"] == ["cc-by-nc-4.0"]


def test_check_results_catches_lost_rows(spark, rules):
    result = run_check(spark, rules, [("kid/a", "permissive", ["mit"])],
                       [("kid/a", "outside/x", "weak", False, "e")])
    with pytest.raises(ValueError, match="went in"):
        check_results(result, 2)  # pretend 2 edges went in


# Writes the DuckDB version's output for the same edges, then compares: no differences.
def test_same_answer_as_duckdb_version(spark, rules, tmp_path):
    clean_rows = [
        ("kid/a", "permissive", ["mit"]),
        ("kid/b", "share_alike", ["cc-by-sa-4.0"]),
        ("mom/nc", "non_commercial", ["cc-by-nc-4.0"]),
    ]
    edge_rows = [
        ("kid/a", "mom/nc", "strong", True, "subset of nc"),
        ("kid/b", "mom/nc", "weak", True, "see nc"),
        ("kid/a", "outside/x", "weak", False, "see x"),
    ]
    spark_result = run_check(spark, rules, clean_rows, edge_rows)

    licenses = {row[0]: row for row in clean_rows}
    python_edges = []
    for child, parent, strength, in_collection, evidence in edge_rows:
        parent_row = licenses.get(parent, (None, None, None))
        python_edges.append({
            "child_id": child, "parent_id": parent, "strength": strength,
            "parent_in_collection": in_collection, "evidence": evidence,
            "child_category": licenses[child][1], "child_license_ids": licenses[child][2],
            "parent_category": parent_row[1], "parent_license_ids": parent_row[2],
        })
    duckdb_file = tmp_path / "duckdb.parquet"
    write_results(check_all(python_edges, rules), duckdb_file)

    duckdb_result = spark.read.parquet(str(duckdb_file))
    assert compare_results(spark_result, duckdb_result) == (0, 0)
