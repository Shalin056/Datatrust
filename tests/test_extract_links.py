"""
test_extract_links.py — checks how parent candidates are found in the source_datasets field and
in huggingface.co/datasets links. Names are resolved with a small fake dictionary (no network).

Imports / uses: datatrust/lineage/extract_links.py, configs/lineage_rules.yaml
Used by: pytest
"""

import pytest

from datatrust.lineage.extract_links import (
    extract_links,
    load_lineage_rules,
    name_from_link,
    name_from_source_value,
    parents_from_hf_links,
    parents_from_source_field,
)
from datatrust.lineage.phrase_links import build_name_index

# Pretend HF answers: old short names redirect to current IDs, like the real API does.
FAKE_HF = {
    "squad": "rajpurkar/squad",
    "rajpurkar/squad": "rajpurkar/squad",
    "imagenet-1k": "ILSVRC/imagenet-1k",
    "ilsvrc/imagenet-1k": "ILSVRC/imagenet-1k",
    "bigcode/the-stack": "bigcode/the-stack",
    "huggingfacefw/fineweb-edu": "HuggingFaceFW/fineweb-edu",
    "thudm/longbench-v2": "zai-org/LongBench-v2",  # renamed owner
    "zai-org/longbench-v2": "zai-org/LongBench-v2",
}


# Fake resolve function: dictionary lookup, None for unknown names.
def resolve(name):
    return FAKE_HF.get(name.lower())


# Loads the real rules file once for all tests in this file.
@pytest.fixture(scope="module")
def rules():
    return load_lineage_rules()


def test_source_value_names(rules):
    assert name_from_source_value("extended|squad", rules) == "squad"
    assert name_from_source_value("HuggingFaceFW/fineweb-edu/sample-350BT", rules) == (
        "HuggingFaceFW/fineweb-edu"
    )


def test_source_values_that_are_not_parents(rules):
    for value in ["original", "extended", "derived", "unknown", "extended|other-nist"]:
        assert name_from_source_value(value, rules) is None, value
    # Raw sources are external by the labeling rules, even though HF has a copy.
    assert name_from_source_value("extended|wikipedia", rules) is None


def test_source_field_candidates(rules):
    values = ["original", "extended|squad", "nobody/unknown"]
    found = parents_from_source_field(values, "a/b", resolve, rules)
    assert [c["parent_id"] for c in found] == ["rajpurkar/squad"]
    assert found[0]["has_cue"] is True
    assert found[0]["method"] == "source_field"


def test_link_names(rules):
    assert name_from_link("bigcode", "the-stack", rules) == "bigcode/the-stack"
    assert name_from_link("imagenet-1k", None, rules) == "imagenet-1k"  # old short link
    assert name_from_link("viewer", None, rules) is None  # an HF page, not a dataset
    assert name_from_link("S2R-HDR-2.", None, rules) == "S2R-HDR-2"  # sentence full stop


def test_link_with_cue(rules):
    card = "A small subset of [the-stack](https://huggingface.co/datasets/bigcode/the-stack)."
    found = parents_from_hf_links(card, "bigcode/the-stack-smol", resolve, rules)
    assert [(c["parent_id"], c["has_cue"]) for c in found] == [("bigcode/the-stack", True)]


def test_link_without_cue(rules):
    card = "How is this different from https://huggingface.co/datasets/rajpurkar/squad ?"
    found = parents_from_hf_links(card, "a/b", resolve, rules)
    assert found[0]["has_cue"] is False


def test_file_path_links_point_to_the_dataset(rules):
    card = "![logo](https://huggingface.co/datasets/ILSVRC/imagenet-1k/resolve/main/logo.png)"
    found = parents_from_hf_links(card, "a/b", resolve, rules)
    assert found[0]["parent_id"] == "ILSVRC/imagenet-1k"


def test_self_links_and_renamed_self_are_ignored(rules):
    card = "Data: https://huggingface.co/datasets/THUDM/LongBench-v2 (our old org name)"
    assert parents_from_hf_links(card, "zai-org/LongBench-v2", resolve, rules) == []


def test_links_inside_code_blocks_are_ignored(rules):
    card = "```python\n# https://huggingface.co/datasets/rajpurkar/squad\n```"
    assert parents_from_hf_links(card, "a/b", resolve, rules) == []


def test_unknown_links_are_dropped(rules):
    card = "See https://huggingface.co/datasets/ghost/deleted-dataset"
    assert parents_from_hf_links(card, "a/b", resolve, rules) == []


def test_extract_links_merges_both_signals(rules):
    card = "Built from https://huggingface.co/datasets/squad and nothing else."
    found = extract_links("a/b", ["extended|squad"], card, resolve, rules)
    assert len(found) == 1
    assert found[0]["parent_id"] == "rajpurkar/squad"
    assert found[0]["methods"] == ["hf_link", "source_field"]
    assert found[0]["has_cue"] is True


# Audit finding H1: an uncued link + a phrase about the SAME parent. The phrase's cue must not
# make the link "cued" — has_cue says "some mention had a cue", link_has_cue stays False.
def test_phrase_cue_does_not_leak_onto_an_uncued_link(rules):
    card = (
        "Compare with https://huggingface.co/datasets/rajpurkar/squad for scores.\n"
        "Our data is a translated version of SQuAD."
    )
    name_index = build_name_index([("rajpurkar/squad", 100)], rules)
    found = extract_links("a/b", [], card, resolve, rules, name_index=name_index)
    assert [c["methods"] for c in found] == [["hf_link", "phrase"]]
    assert found[0]["has_cue"] is True
    assert found[0]["link_has_cue"] is False


def test_a_cued_link_keeps_its_link_cue_after_merging(rules):
    card = "Derived from https://huggingface.co/datasets/rajpurkar/squad.\nA version of SQuAD."
    name_index = build_name_index([("rajpurkar/squad", 100)], rules)
    found = extract_links("a/b", [], card, resolve, rules, name_index=name_index)
    assert found[0]["link_has_cue"] is True


def test_no_signals_means_no_parents(rules):
    assert extract_links("a/b", [], "Just a dataset about cats.", resolve, rules) == []


# Audit finding L3: hf.co is Hugging Face's short address; look-alike sites don't count.
@pytest.mark.parametrize(
    "text, expected",
    [
        ("Based on https://hf.co/datasets/bigcode/the-stack", ["bigcode/the-stack"]),
        ("[x](hf.co/datasets/bigcode/the-stack)", ["bigcode/the-stack"]),
        ("https://xhf.co/datasets/bigcode/the-stack", []),
    ],
)
def test_short_hf_links(text, expected, rules):
    found = parents_from_hf_links(text, "a/b", resolve, rules)
    assert [c["parent_id"] for c in found] == expected
