"""
test_build_graph_spark.py — runs the real Spark lineage-graph functions on a tiny hand-made
example and checks the edges table.

Run inside Docker (PySpark lives only there):
  docker compose run --rm pipeline pytest tests/spark -v
On Windows this file is skipped automatically.

Imports / uses: datatrust/lineage/build_graph.py, datatrust/lineage/name_resolver.py,
                datatrust/pipelines/spark_session.py, pyspark
Used by: pytest
"""

import pytest

pytest.importorskip("pyspark")

from pyspark.sql.types import (  # noqa: E402
    ArrayType,
    BooleanType,
    LongType,
    StringType,
    StructField,
    StructType,
)

from datatrust.lineage.build_graph import (  # noqa: E402
    add_collection_flag,
    check_edges,
    extract_edges,
)
from datatrust.lineage.extract_links import load_lineage_rules  # noqa: E402
from datatrust.lineage.name_resolver import NameResolver  # noqa: E402
from datatrust.lineage.phrase_links import build_name_index  # noqa: E402
from datatrust.pipelines.raw_schemas import CARDS_SCHEMA  # noqa: E402
from datatrust.pipelines.spark_session import create_spark  # noqa: E402

CLEAN_SCHEMA = StructType([
    StructField("dataset_id", StringType()),
    StructField("downloads", LongType()),
    StructField("likely_not_a_dataset", BooleanType()),
    StructField("has_card", BooleanType()),
    StructField("source_datasets", ArrayType(StringType())),
])


# One Spark session shared by every test in this file.
@pytest.fixture(scope="module")
def spark():
    session = create_spark("tests")
    yield session
    session.stop()


# A tiny world:
#   kid/xquad    field "extended|squad" + "a translated version of SQuAD" -> strong edge
#   kid/mirror   link to an OUTSIDE dataset with a cue  -> strong, not in collection
#   kid/mention  link to squad WITHOUT a cue            -> weak edge
#   kid/plain    nothing                                -> no edges
@pytest.fixture(scope="module")
def edges(spark):
    clean = spark.createDataFrame(
        [
            ("rajpurkar/squad", 500, False, True, []),
            ("kid/xquad", 10, False, True, ["extended|squad"]),
            ("kid/mirror", 10, False, True, []),
            ("kid/mention", 10, False, True, []),
            ("kid/plain", 10, False, True, []),
        ],
        CLEAN_SCHEMA,
    )
    link = "https://huggingface.co/datasets/"
    cards = spark.createDataFrame(
        [
            ("rajpurkar/squad", "ok", 200, "The original.", False, "t"),
            ("kid/xquad", "ok", 200, "A translated version of SQuAD.", False, "t"),
            ("kid/mirror", "ok", 200, f"A mirror of {link}outside/big-corpus here.", False, "t"),
            ("kid/mention", "ok", 200, f"Unlike {link}rajpurkar/squad we ask more.", False, "t"),
            ("kid/plain", "ok", 200, "Just cats.", False, "t"),
        ],
        CARDS_SCHEMA,
    )
    # Offline resolver: the collected IDs + a pretend cache (as refresh_names would have saved).
    resolver = NameResolver([row[0] for row in clean.collect()], client=None)
    resolver.cache = {"squad": "rajpurkar/squad", "outside/big-corpus": "outside/big-corpus"}
    rules = load_lineage_rules()
    name_index = build_name_index([("rajpurkar/squad", 500)], rules)

    result = add_collection_flag(extract_edges(clean, cards, resolver, rules, name_index), clean)
    check_edges(result)
    return {(row["child_id"], row["parent_id"]): row.asDict() for row in result.collect()}


def test_expected_edges_only(edges):
    assert set(edges) == {
        ("kid/xquad", "rajpurkar/squad"),
        ("kid/mirror", "outside/big-corpus"),
        ("kid/mention", "rajpurkar/squad"),
    }


def test_field_and_phrase_merge_into_one_strong_edge(edges):
    row = edges[("kid/xquad", "rajpurkar/squad")]
    assert row["strength"] == "strong"
    assert row["methods"] == ["phrase", "source_field"]
    assert row["parent_in_collection"] is True


def test_cued_link_to_outside_parent(edges):
    row = edges[("kid/mirror", "outside/big-corpus")]
    assert row["strength"] == "strong"
    assert row["parent_in_collection"] is False


def test_uncued_link_is_weak(edges):
    assert edges[("kid/mention", "rajpurkar/squad")]["strength"] == "weak"


def test_check_edges_catches_self_edges(spark):
    bad = spark.createDataFrame([("a/b", "A/B", "strong")], ["child_id", "parent_id", "strength"])
    with pytest.raises(ValueError, match="itself"):
        check_edges(bad)


def test_check_edges_catches_duplicates(spark):
    bad = spark.createDataFrame(
        [("a/b", "c/d", "strong"), ("a/b", "C/D", "weak")], ["child_id", "parent_id", "strength"]
    )
    with pytest.raises(ValueError, match="more than once"):
        check_edges(bad)
