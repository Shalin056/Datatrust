"""
test_license_conflicts.py — checks the child-vs-parent license rules, the rules file, and that
results are written to Parquet correctly.

Imports / uses: datatrust/checks/license_conflicts.py, configs/license_rules.yaml, duckdb
Used by: pytest
"""

import duckdb
import pytest

from datatrust.checks import license_conflicts
from datatrust.checks.license_conflicts import (
    check_all,
    check_edge,
    load_conflict_rules,
    read_edges_with_licenses,
    write_results,
)
from tests.conftest import write_table, write_tiny_collection


# Loads the real rules file once for all tests in this file.
@pytest.fixture(scope="module")
def rules():
    return load_conflict_rules()


@pytest.mark.parametrize(
    "parent, child, expected",
    [
        ("non_commercial", "permissive", "conflict"),  # NC parent, MIT child
        ("non_commercial", "non_commercial", "ok"),
        ("share_alike", "permissive", "conflict"),  # CC BY-SA parent, MIT child
        ("share_alike", "share_alike", "ok"),
        ("share_alike", "non_commercial", "conflict"),  # adds a restriction
        ("no_derivatives", "non_commercial", "conflict"),  # no derived data at all
        ("restricted_use", "permissive", "conflict"),  # RAIL limits dropped
        ("restricted_use", "restricted_use", "ok"),
        ("permissive", "non_commercial", "ok"),  # a child may be STRICTER
        ("public_domain", "permissive", "ok"),
    ],
)
def test_check_edge(rules, parent, child, expected):
    assert check_edge(parent, child, rules)[0] == expected


def test_conflict_has_a_reason(rules):
    status, reason = check_edge("non_commercial", "permissive", rules)
    assert status == "conflict"
    assert "commercial" in reason


def test_unknown_licenses_are_never_called_ok(rules):
    assert check_edge(None, "permissive", rules) == ("parent_unknown", None)  # outside parent
    assert check_edge("custom", "permissive", rules)[0] == "parent_unknown"
    assert check_edge("non_commercial", "missing", rules)[0] == "child_unknown"
    assert check_edge("non_commercial", "custom", rules)[0] == "child_unknown"


def test_rules_file_typo_fails_loudly(tmp_path):
    bad = tmp_path / "rules.yaml"
    bad.write_text(
        "unknown_categories: [missing]\n"
        "conflicts:\n  non_comercial: {child_categories: [permissive], reason: x}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="non_comercial"):
        load_conflict_rules(bad)


def test_check_all_and_write(tmp_path, rules):
    edges = [
        {"child_id": "kid/a", "parent_id": "mom/nc", "strength": "strong",
         "parent_in_collection": True, "evidence": "subset of nc", "child_category": "permissive",
         "child_license_ids": ["mit"], "parent_category": "non_commercial",
         "parent_license_ids": ["cc-by-nc-4.0"]},
        {"child_id": "kid/b", "parent_id": "outside/x", "strength": "weak",
         "parent_in_collection": False, "evidence": "see x", "child_category": "permissive",
         "child_license_ids": ["mit"], "parent_category": None, "parent_license_ids": None},
    ]
    checked = check_all(edges, rules)
    assert [e["status"] for e in checked] == ["conflict", "parent_unknown"]

    output = tmp_path / "conflicts.parquet"
    write_results(checked, output)
    rows = duckdb.sql(
        f"SELECT child_id, status, parent_license_ids FROM read_parquet('{output.as_posix()}') "
        "ORDER BY child_id"
    ).fetchall()
    assert rows == [("kid/a", "conflict", ["cc-by-nc-4.0"]), ("kid/b", "parent_unknown", None)]


# Writes three lineage edges that use the tiny collection.
# Inputs: root — the fake project folder.
# Returns: the path pattern of the edges table.
def write_edges(root):
    return write_table(root / "data" / "output" / "lineage_edges.parquet", """
        SELECT *, 'a line' AS evidence FROM (VALUES
            ('KID/A', 'Mom/NC', 'strong', true),
            ('kid/b', 'outside/x', 'weak', false),
            ('ghost/child', 'mom/nc', 'weak', true)
        ) AS t(child_id, parent_id, strength, parent_in_collection)
    """)


# The DuckDB join: IDs match whatever their capitals, an outside parent is kept with no license,
# and an edge whose child is not in the collection is dropped.
def test_read_edges_with_licenses(fake_project):
    root = fake_project(license_conflicts)
    clean = write_tiny_collection(root)
    edges = read_edges_with_licenses(write_edges(root), clean)
    assert [(e["child_id"], e["child_category"], e["parent_category"]) for e in edges] == [
        ("KID/A", "permissive", "non_commercial"), ("kid/b", "permissive", None)]


def test_main_writes_the_result(fake_project, capsys):
    root = fake_project(license_conflicts)
    write_tiny_collection(root)
    write_edges(root)
    assert license_conflicts.main() == 0
    assert "Conflicts on STRONG edges (1)" in capsys.readouterr().out
    output = root / "data" / "output" / license_conflicts.OUTPUT_NAME
    rows = duckdb.sql("SELECT status FROM read_parquet(?) ORDER BY child_id",
                      params=[output.as_posix()]).fetchall()
    assert rows == [("conflict",), ("parent_unknown",)]


def test_main_without_inputs_returns_one(fake_project, capsys):
    fake_project(license_conflicts)
    assert license_conflicts.main() == 1
    assert "Missing" in capsys.readouterr().out
