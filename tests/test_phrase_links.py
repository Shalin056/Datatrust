"""
test_phrase_links.py — checks how parent datasets named in sentences ("based on SQuAD") are found.

Imports / uses: datatrust/lineage/phrase_links.py, datatrust/lineage/extract_links.py,
                configs/lineage_rules.yaml
Used by: pytest
"""

import pytest

from datatrust.lineage.extract_links import extract_links, load_lineage_rules
from datatrust.lineage.phrase_links import (
    build_name_index,
    find_phrase_mentions,
    is_matchable,
    match_names,
    name_key,
    window_words,
)

# A small pretend list of known datasets: (id, downloads).
KNOWN = [
    ("rajpurkar/squad", 500),
    ("someone/squad", 5),  # same name, fewer downloads -> loses
    ("eriktks/conll2003", 300),
    ("allenai/c4", 900),
    ("google-research-datasets/natural_questions", 400),
    ("joelniklaus/Multi_Legal_Pile", 50),
    ("Rowan/hellaswag", 70),
    ("someone/data", 999),  # generic name -> never matchable
    ("someone/quality", 10),
]


# Loads the real rules once for all tests in this file.
@pytest.fixture(scope="module")
def rules():
    return load_lineage_rules()


# Builds the name index from KNOWN once.
@pytest.fixture(scope="module")
def index(rules):
    return build_name_index(KNOWN, rules)


def test_name_key():
    assert name_key("CoNLL-2003") == "conll2003"
    assert name_key("Natural Questions") == "naturalquestions"


def test_matchable_names(rules):
    assert is_matchable("squad", rules)
    assert is_matchable("c4", rules)  # short but letters + digits
    assert not is_matchable("qa", rules)
    assert not is_matchable("data", rules)  # generic word
    assert not is_matchable("wikipedia", rules)  # raw source


def test_index_prefers_most_downloaded(index):
    assert index["squad"] == "rajpurkar/squad"
    assert "data" not in index


def test_window_stops_at_sentence_end():
    assert window_words("SQuAD. Then we added more", 10) == ["SQuAD"]
    assert window_words("C4.", 10) == ["C4"]


def test_window_turns_markdown_links_into_words():
    assert window_words("[SQuAD](https://x) and more", 10) == ["SQuAD", "and", "more"]
    assert window_words("**MATH** v1.1", 10) == ["MATH", "v1.1"]


def test_match_names_reads_a_list(index):
    words = window_words("the SQuAD, CoNLL-2003 and HellaSwag datasets", 10)
    assert match_names(words, index) == ["rajpurkar/squad", "eriktks/conll2003", "Rowan/hellaswag"]


def test_second_name_needs_a_joining_word(index):
    # Real case (reasoning-machines/gsm-hard): "version of gsm8k math reasoning dataset".
    # "C4" right after "SQuAD" without "and"/"," is not read as a second parent.
    assert match_names(["SQuAD", "C4", "dataset"], index) == ["rajpurkar/squad"]


def test_lowercase_ordinary_words_are_not_names(rules):
    index = build_name_index([("livebench/language", 10)], rules)
    assert match_names(["language", "type"], index) == []
    assert match_names(["Language", "type"], index) == ["livebench/language"]


def test_match_names_multi_word_name(index):
    assert match_names(["Natural", "Questions"], index) == [
        "google-research-datasets/natural_questions"
    ]


def test_match_names_must_start_right_after_cue(index):
    # "quality" is a known dataset name, but it is not right after the cue.
    assert match_names(["our", "measured", "quality", "indicators"], index) == []


def test_find_phrase_mentions(rules, index):
    card = "XQuAD is a translated version of SQuAD into ten languages."
    assert [p for p, _ in find_phrase_mentions(card, "google/xquad", index, rules)] == [
        "rajpurkar/squad"
    ]


def test_filtered_version_with_underscore_name(rules, index):
    card = "This is a filtered version of the MultiLegalPile dataset, plus Wikipedia."
    found = find_phrase_mentions(card, "a/b", index, rules)
    assert [p for p, _ in found] == ["joelniklaus/Multi_Legal_Pile"]


def test_no_cue_no_match(rules, index):
    card = "We compare our results with SQuAD and C4."
    assert find_phrase_mentions(card, "a/b", index, rules) == []


def test_self_is_never_a_parent(rules, index):
    card = "This is a mirror of SQuAD."
    assert find_phrase_mentions(card, "rajpurkar/squad", index, rules) == []


def test_code_blocks_are_ignored(rules, index):
    card = "```\n# based on squad\n```"
    assert find_phrase_mentions(card, "a/b", index, rules) == []


def test_extract_links_adds_phrase_method(rules, index):
    found = extract_links("a/b", [], "A subset of C4.", lambda name: None, rules, name_index=index)
    assert [(c["parent_id"], c["methods"], c["has_cue"]) for c in found] == [
        ("allenai/c4", ["phrase"], True)
    ]
    assert found[0]["evidence"] == "subset of C4"


def test_extract_links_without_index_skips_phrases(rules):
    assert extract_links("a/b", [], "A subset of C4.", lambda name: None, rules) == []
