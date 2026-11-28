"""
test_card_text.py — checks card cleaning, words, shingles, Jaccard similarity and the
duplicate rules file.

Imports / uses: datatrust/checks/card_text.py, configs/duplicate_rules.yaml
Used by: pytest
"""

import re

import pytest

from datatrust.checks.card_text import (
    CLEAN_PATTERNS,
    card_shingles,
    clean_for_compare,
    jaccard,
    load_duplicate_rules,
    shingles,
    words_of,
)


def test_front_matter_is_removed():
    card = "---\nlicense: mit\ntags:\n- text\n---\n# My Data\nReal words here."
    assert words_of(clean_for_compare(card)) == ["my", "data", "real", "words", "here"]


def test_dashes_later_in_the_card_are_kept():
    # Only front matter at the very TOP is removed, not a --- line in the middle.
    card = "# Title\nIntro.\n---\nmiddle text\n---\nEnd."
    assert "middle" in words_of(clean_for_compare(card))


def test_comments_links_and_tags_are_removed():
    card = "Hello <!-- fill this in --> see https://example.com/x.zip <img src='a.png'> bye"
    assert words_of(clean_for_compare(card)) == ["hello", "see", "bye"]


def test_words_in_any_language_and_underscores_split():
    assert words_of(clean_for_compare("Café 数据集 load_dataset(v2)")) == [
        "café", "数据集", "load", "dataset", "v2"
    ]


def test_no_card_gives_no_words():
    assert clean_for_compare(None) == ""
    assert card_shingles(None, 5) == []


def test_shingles_are_runs_of_words_unique_and_sorted():
    words = ["a", "b", "c", "a", "b", "c"]
    assert shingles(words, 3) == ["a b c", "b c a", "c a b"]  # "a b c" appears twice, kept once


def test_too_few_words_gives_no_shingles():
    assert shingles(["only", "three", "words"], 5) == []


@pytest.mark.parametrize(
    "first, second, expected",
    [
        (["x", "y"], ["x", "y"], 1.0),  # identical
        (["x"], ["y"], 0.0),  # nothing shared
        (["x", "y", "z"], ["y", "z", "w"], 0.5),  # 2 shared of 4 different
        ([], [], 0.0),  # two empty cards are NOT duplicates
    ],
)
def test_jaccard(first, second, expected):
    assert jaccard(first, second) == expected


def test_a_copied_card_with_new_links_is_still_a_match():
    original = "# SQuAD\nA reading comprehension dataset of questions on Wikipedia articles. " * 3
    copy = original + " Mirror of https://huggingface.co/datasets/rajpurkar/squad"
    # The URL is removed; only "mirror of" adds new shingles.
    assert jaccard(card_shingles(original, 5), card_shingles(copy, 5)) > 0.8


def test_patterns_are_valid_regexes():
    for _name, pattern in CLEAN_PATTERNS:
        re.compile(pattern)


def test_real_rules_file_loads():
    rules = load_duplicate_rules()
    assert rules["shingle_words"] == 5
    assert rules["keep_jaccard"] <= rules["duplicate_jaccard"]


def test_bad_rules_fail_loudly(tmp_path):
    bad = tmp_path / "rules.yaml"
    bad.write_text(
        "shingle_words: 5\nmin_shingles: 20\nnum_hash_tables: 10\nboilerplate_card_share: 0.02\n"
        "keep_jaccard: 0.9\nduplicate_jaccard: 0.8\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="keep_jaccard"):
        load_duplicate_rules(bad)
