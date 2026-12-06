"""
test_duplicates_spark.py — checks the Spark near-duplicate job (Step 5.7b): Spark's words and
shingles must equal the plain-Python reference (card_text.py), template shingles are removed,
MinHash LSH finds a copied card, and its Jaccard equals the Python jaccard().

Run inside Docker (PySpark lives only there):
  docker compose run --rm pipeline pytest tests/spark -v
On Windows this file is skipped automatically.

Imports / uses: datatrust/checks/duplicates.py, datatrust/checks/card_text.py,
                datatrust/pipelines/spark_session.py, pyspark
Used by: pytest
"""

import pytest

pytest.importorskip("pyspark")

from datatrust.checks.card_text import (  # noqa: E402
    card_shingles,
    clean_for_compare,
    jaccard,
    load_duplicate_rules,
    words_of,
)
from datatrust.checks.duplicates import (  # noqa: E402
    add_shingles,
    add_words,
    check_pairs,
    exact_pairs,
    find_pairs,
    measure_recall,
    remove_boilerplate,
)
from datatrust.pipelines.spark_session import create_spark  # noqa: E402

CARDS_SCHEMA = "dataset_id STRING, author STRING, card_text STRING"

# Tricky cards for "Spark and Python must agree".
TRICKY = [
    ("t/front", "t", "---\nlicense: mit\n---\n# Title\nSome Words here."),
    ("t/dashes", "t", "# T\nIntro.\n---\nmiddle\n---\nEnd."),
    ("t/noise", "t", "Hi <!-- note\nmore --> see https://x.org/a?b=1 <img src='a.png'> bye"),
    ("t/lang", "t", "Café 数据集 load_dataset(v2) ÉCOLE naïve"),
    # Found on real cards: emoji with an invisible modifier, superscripts, circled letters.
    ("t/symbols", "t", "⚠️ Note: area in km² ℹ️ info Ⓡ yahoo ✅ done"),
    ("t/empty", "t", None),
]

# A sentence long enough to make many shingles; each card mixes it with its own words.
STORY = (
    "this corpus contains questions written by crowd workers about wikipedia articles and the "
    "answer to every question is a span of text from the corresponding reading passage "
)


# One Spark session shared by every test in this file.
@pytest.fixture(scope="module")
def spark():
    session = create_spark("tests")
    yield session
    session.stop()


# Test rules: the real file, but with a boilerplate share that makes sense for 5 cards.
@pytest.fixture(scope="module")
def rules():
    real = load_duplicate_rules()
    return {**real, "boilerplate_card_share": 0.5, "min_shingles": 5}


def test_spark_words_match_python(spark):
    df = add_words(spark.createDataFrame(TRICKY, CARDS_SCHEMA))
    for row in df.collect():
        text = dict((r[0], r[2]) for r in TRICKY)[row["dataset_id"]]
        assert row["words"] == words_of(clean_for_compare(text)), row["dataset_id"]


def test_spark_shingles_match_python(spark):
    df = add_shingles(add_words(spark.createDataFrame(TRICKY, CARDS_SCHEMA)), 2)
    for row in df.collect():
        text = dict((r[0], r[2]) for r in TRICKY)[row["dataset_id"]]
        assert row["shingles"] == card_shingles(text, 2), row["dataset_id"]


# A tiny world of 5 cards:
#   orig/squad, copy/squad  — the same story (+ a link and one different word) -> near-duplicate
#   x/cats, y/dogs, z/birds — unrelated; all 5 share one TEMPLATE line, which must be ignored
@pytest.fixture(scope="module")
def world(spark, rules):
    template = "dataset card for this dataset table of contents dataset description "
    cards = [
        ("orig/squad", "orig", template + STORY * 2 + "original release"),
        ("copy/squad", "copy", template + STORY * 2 + "mirror of https://hf.co/x copied release"),
        ("x/cats", "x", template + "pictures of cats sitting on warm laptops in the sun all day"),
        ("y/dogs", "y", template + "recordings of dogs barking at the mail carrier every morning"),
        ("z/birds", "z", template + "notes on birds singing in city parks during the early spring"),
    ]
    shingled = add_shingles(add_words(spark.createDataFrame(cards, CARDS_SCHEMA)), 5)
    kept, boilerplate = remove_boilerplate(shingled, rules)
    return {"cards": cards, "kept": kept.cache(), "boilerplate": boilerplate}


def test_template_shingles_are_removed(world):
    template_shingle = "table of contents dataset description"
    assert template_shingle in [row["shingle"] for row in world["boilerplate"].collect()]
    for row in world["kept"].collect():
        assert template_shingle not in row["shingles"]


def test_lsh_finds_the_copy_with_the_exact_jaccard(world, rules):
    pairs = find_pairs(world["kept"], rules)
    check_pairs(pairs, rules)
    rows = pairs.collect()
    assert [(r["dataset_a"], r["dataset_b"]) for r in rows] == [("copy/squad", "orig/squad")]
    row = rows[0]
    assert row["is_near_duplicate"] is True
    assert row["same_author"] is False
    # Same number as the plain-Python jaccard() on the same (template-free) shingles.
    shingles = {r["dataset_id"]: r["shingles"] for r in world["kept"].collect()}
    assert row["jaccard"] == pytest.approx(jaccard(shingles["copy/squad"], shingles["orig/squad"]))


def test_exact_pairs_agree_and_recall_is_full(world, rules):
    lsh = find_pairs(world["kept"], rules)
    exact = exact_pairs(world["kept"], rules)
    exact_rows = exact.collect()
    assert [(r["dataset_a"], r["dataset_b"]) for r in exact_rows] == [("copy/squad", "orig/squad")]
    assert exact_rows[0]["jaccard"] == pytest.approx(lsh.collect()[0]["jaccard"])
    assert measure_recall(lsh, exact)["recall"] == 1.0


def test_check_pairs_catches_self_pairs(spark, rules):
    schema = "dataset_a STRING, dataset_b STRING, jaccard DOUBLE"
    bad = spark.createDataFrame([("a/b", "a/b", 0.9)], schema)
    with pytest.raises(ValueError, match="a < b"):
        check_pairs(bad, rules)
