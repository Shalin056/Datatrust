"""
test_make_review_page.py — checks how the human-review sample is picked, that the page is blind
(no hidden answers in it), and that a finished review can't be overwritten by accident.

Imports / uses: datatrust/review/make_review_page.py, tests/conftest.py (fake_project)
Used by: pytest
"""

import csv
import json
import random

import pytest

from datatrust.review import make_review_page
from datatrust.review.make_review_page import (
    DATA_MARK,
    TEMPLATE_FILE,
    build_review,
    pick_lineage_rows,
    pick_pairs,
    render_page,
)
from tests.conftest import write_table, write_tiny_collection


# Builds one pair like read_pairs() returns.
def pair(a, b, near=True):
    return {"dataset_a": a, "dataset_b": b, "jaccard": 0.9 if near else 0.6,
            "is_near_duplicate": near}


def test_lineage_rows_come_evenly_from_the_groups():
    rows = [{"dataset_id": f"{stratum}/{number}", "stratum": stratum}
            for stratum in ("source_field", "hf_link", "phrase", "no_signal")
            for number in range(10)]
    picked = pick_lineage_rows(rows, 10, random.Random(1))
    counts = [sum(row["stratum"] == s for row in picked) for s in ("source_field", "no_signal")]
    assert counts == [3, 2]  # 10 = 3 + 3 + 2 + 2
    assert len({row["dataset_id"] for row in picked}) == 10
    # The same seed gives the same sample; asking for too many gives all of them, once.
    assert pick_lineage_rows(rows, 10, random.Random(1)) == picked
    assert len(pick_lineage_rows(rows, 99, random.Random(1))) == 40


def test_pairs_use_each_dataset_once():
    family = [pair("a/1", "a/2"), pair("a/1", "a/3"), pair("a/2", "a/3")]  # one family of copies
    pairs = family + [pair("b/1", "b/2"), pair("a/1", "c/1", near=False),
                      pair("d/1", "d/2", near=False)]
    picked = pick_pairs(pairs, 5, 5, random.Random(1))
    names = [name for p in picked for name in (p["dataset_a"], p["dataset_b"])]
    assert len(names) == len(set(names))
    assert sum(p["is_near_duplicate"] for p in picked) == 2  # one of the family, and b/1-b/2


def test_page_items_do_not_contain_the_hidden_answers():
    rows = [{"dataset_id": "kid/a", "true_parents": "mom/secret", "confidence": "sure"}]
    items, key = build_review(rows, [pair("x/1", "x/2")], {"kid/a": "card"}, random.Random(1))
    assert [item["item"] for item in items] == ["L01", "D01"]
    # Only these fields reach the page.
    assert all(set(item) == {"item", "kind", "dataset_a", "dataset_b", "card_a", "card_b"}
               for item in items)
    assert "secret" not in json.dumps(items)
    assert [(row["hidden_answer"], row["hidden_detail"]) for row in key] == [
        ("mom/secret", "sure"), ("same", "0.9000")]


def test_card_text_cannot_break_out_of_the_page():
    items = [{"card_a": "</script><script>alert(1)</script>"}]
    page = render_page(items, f"<script>const ITEMS = {DATA_MARK};</script>")
    assert page.count("</script>") == 1
    # The text itself survives: reading the data back gives the same card.
    assert json.loads(page.split("= ")[1].split(";</script>")[0]) == items


def test_real_template_has_one_place_for_the_items():
    assert "kid/a" in render_page([{"item": "kid/a"}], TEMPLATE_FILE.read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        render_page([], "no mark here")


def test_main_builds_the_review_once(fake_project, capsys):
    root = fake_project(make_review_page)
    assert make_review_page.main([]) == 1  # inputs are missing
    write_tiny_collection(root)
    labels = root / make_review_page.GOLD_FILE
    labels.parent.mkdir(parents=True)
    labels.write_text("dataset_id,stratum,true_parents,confidence\n"
                      "kid/a,source_field,mom/hidden,sure\nkid/b,phrase,,\n", encoding="utf-8")
    write_table(root / "data/output/card_duplicates.parquet",
                "SELECT 'kid/a' dataset_a, 'kid/b' dataset_b, 0.95 jaccard, true is_near_duplicate")

    assert make_review_page.main([]) == 0
    page = (root / "data/output" / make_review_page.PAGE_NAME).read_text(encoding="utf-8")
    assert "Small." in page and "mom/hidden" not in page and "0.95" not in page
    with open(root / make_review_page.KEY_FILE, encoding="utf-8", newline="") as file:
        assert [row["item"] for row in csv.DictReader(file)] == ["L01", "D01"]  # kid/b: no label

    assert make_review_page.main([]) == 1  # a second run must not replace the sample
    assert make_review_page.main(["--force"]) == 0
