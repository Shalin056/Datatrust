"""
license_conflicts.py — walks every lineage edge (child -> parent) and checks whether the child's
license breaks the parent's license. Example: the parent is non-commercial, the child says MIT.

Every edge gets one status:
  conflict        the licenses clash (a reason is given)
  ok              the licenses fit together
  parent_unknown  the parent is outside our 5,000 datasets, or its license is custom/unclear/missing
  child_unknown   the child's own license is custom/unclear/missing
Only STRONG edges should ever be shown as a warning (see datatrust/lineage/edges.py).

The rules are plain Python (testable on Windows). The job uses DuckDB, not Spark: it is a join of
~2,300 small rows, and DuckDB does that instantly on any computer — the right tool for the size.

Run (Windows, no Docker):
  python -m datatrust.checks.license_conflicts

Imports / uses: configs/license_rules.yaml, PyYAML, duckdb, datatrust/config.py,
                datatrust/pipelines/normalize_license.py (CATEGORY_ORDER),
                data/output/lineage_edges.parquet (Step 5.5), data/clean/datasets.parquet (Step 4.5)
Used by: you (command line), tests/test_license_conflicts.py; the trust score (Step 6)
"""

import sys

import duckdb
import yaml

from datatrust.config import PROJECT_ROOT, load_settings, project_path
from datatrust.pipelines.normalize_license import CATEGORY_ORDER

RULES_FILE = PROJECT_ROOT / "configs" / "license_rules.yaml"
OUTPUT_NAME = "license_conflicts.parquet"


# Reads configs/license_rules.yaml.
# Inputs: path — the rules file.
# Returns: dict with "unknown_categories" (set) and "conflicts"
#          ({parent_category: {"child_categories": set, "reason": text}}).
def load_conflict_rules(path=RULES_FILE):
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    # A typo ("non_comercial") would silently never match, so check every name now.
    named = set(raw["unknown_categories"]) | set(raw["conflicts"])
    for rule in raw["conflicts"].values():
        named |= set(rule["child_categories"])
    unknown_names = named - set(CATEGORY_ORDER)
    if unknown_names:
        raise ValueError(f"Unknown license categories in {path}: {sorted(unknown_names)}")
    conflicts = {
        parent: {
            "child_categories": set(rule["child_categories"]),
            "reason": rule["reason"].strip(),
        }
        for parent, rule in raw["conflicts"].items()
    }
    return {"unknown_categories": set(raw["unknown_categories"]), "conflicts": conflicts}


# Checks ONE edge.
# Inputs: parent_category — the parent's license category, or None if the parent is not one of
#         our datasets; child_category — the child's license category;
#         rules — from load_conflict_rules().
# Returns: (status, reason). reason is None unless status is "conflict".
def check_edge(parent_category, child_category, rules):
    unknown = rules["unknown_categories"]
    if parent_category is None or parent_category in unknown:
        return "parent_unknown", None
    if child_category is None or child_category in unknown:
        return "child_unknown", None
    rule = rules["conflicts"].get(parent_category)
    if rule and child_category in rule["child_categories"]:
        return "conflict", rule["reason"]
    return "ok", None


# Reads every edge with the license category of its child and its parent (parent may be missing).
# Inputs: edges_glob, clean_glob — paths of the two Parquet tables (forward slashes).
# Returns: list of dicts, one per edge.
def read_edges_with_licenses(edges_glob, clean_glob):
    # $edges and $clean are filled in by DuckDB itself, so a "'" in a folder name can't break
    # the query (audit L6).
    query = """
        SELECT e.child_id, e.parent_id, e.strength, e.parent_in_collection, e.evidence,
               c.license_category AS child_category, c.license_ids AS child_license_ids,
               p.license_category AS parent_category, p.license_ids AS parent_license_ids
        FROM read_parquet($edges) AS e
        JOIN read_parquet($clean) AS c ON lower(c.dataset_id) = lower(e.child_id)
        LEFT JOIN read_parquet($clean) AS p ON lower(p.dataset_id) = lower(e.parent_id)
        ORDER BY e.child_id, e.parent_id
    """
    result = duckdb.sql(query, params={"edges": edges_glob, "clean": clean_glob})
    return [dict(zip(result.columns, row, strict=True)) for row in result.fetchall()]


# Adds status and reason to every edge.
# Inputs: edges — from read_edges_with_licenses(); rules — load_conflict_rules().
# Returns: the same dicts, each with "status" and "reason".
def check_all(edges, rules):
    for edge in edges:
        edge["status"], edge["reason"] = check_edge(
            edge["parent_category"], edge["child_category"], rules
        )
    return edges


# Writes the checked edges to a Parquet file with DuckDB.
# Inputs: edges — from check_all(); output_path — where to write.
# Returns: nothing.
def write_results(edges, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute("""
        CREATE TABLE checked (
            child_id VARCHAR, parent_id VARCHAR, strength VARCHAR, parent_in_collection BOOLEAN,
            child_category VARCHAR, child_license_ids VARCHAR[],
            parent_category VARCHAR, parent_license_ids VARCHAR[],
            status VARCHAR, reason VARCHAR, evidence VARCHAR
        )
    """)
    columns = ["child_id", "parent_id", "strength", "parent_in_collection", "child_category",
               "child_license_ids", "parent_category", "parent_license_ids", "status", "reason",
               "evidence"]
    connection.executemany(
        f"INSERT INTO checked VALUES ({', '.join('?' for _ in columns)})",
        [[edge[column] for column in columns] for edge in edges],
    )
    connection.table("checked").write_parquet(output_path.as_posix())
    connection.close()


# Prints counts by strength and status, and every conflict on a strong edge.
# Inputs: edges — from check_all().
# Returns: nothing.
def print_summary(edges):
    counts = {}
    for edge in edges:
        key = (edge["strength"], edge["status"])
        counts[key] = counts.get(key, 0) + 1
    print("\nstrength  status           edges")
    for (strength, status), number in sorted(counts.items()):
        print(f"{strength:<9} {status:<16} {number:>5}")

    strong = [e for e in edges if e["strength"] == "strong" and e["status"] == "conflict"]
    print(f"\nConflicts on STRONG edges ({len(strong)}):")
    for edge in strong:
        print(f"  {edge['child_id']} ({', '.join(edge['child_license_ids'] or [])}) <- "
              f"{edge['parent_id']} ({', '.join(edge['parent_license_ids'] or [])})")


# Runs the license-conflict check.
# Inputs: none.
# Returns: 0 if it worked, 1 if an input is missing.
def main():
    settings = load_settings()
    edges_path = project_path(settings["paths"]["output_dir"]) / "lineage_edges.parquet"
    clean_path = project_path(settings["paths"]["clean_dir"]) / "datasets.parquet"
    for path in (edges_path, clean_path):
        if not path.exists():
            print(f"Missing {path}. Run the earlier steps first (4.5 and 5.5).")
            return 1

    edges = read_edges_with_licenses(
        (edges_path / "*.parquet").as_posix(), (clean_path / "*.parquet").as_posix()
    )
    edges = check_all(edges, load_conflict_rules())
    output_path = project_path(settings["paths"]["output_dir"]) / OUTPUT_NAME
    write_results(edges, output_path)
    print(f"Checked {len(edges)} edges -> {output_path}")
    print_summary(edges)
    print("\nThese are simplified, automatic readings of licenses — not legal advice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
