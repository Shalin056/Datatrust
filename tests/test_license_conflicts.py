"""
test_license_conflicts.py — checks the child-vs-parent license rules, the rules file, and that
results are written to Parquet correctly.

Imports / uses: datatrust/checks/license_conflicts.py, configs/license_rules.yaml, duckdb
Used by: pytest
"""

import duckdb
import pytest

from datatrust.checks.license_conflicts import (
    check_all,
    check_edge,
    load_conflict_rules,
    write_results,
)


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
