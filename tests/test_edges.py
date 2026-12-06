"""
test_edges.py — checks how parent candidates become strong or weak lineage edges.

Imports / uses: datatrust/lineage/edges.py
Used by: pytest
"""

import pytest

from datatrust.lineage.edges import (
    POLICY_NAMES,
    STRONG_POLICY,
    edge_strength,
    keep_candidate,
    to_edge_rows,
)


# Builds one candidate like extract_links() returns.
def candidate(methods, has_cue, parent_id="a/parent"):
    return {"parent_id": parent_id, "methods": methods, "evidence": "line", "has_cue": has_cue}


def test_strong_policy_is_the_one_chosen_in_step_5_4():
    assert STRONG_POLICY == "field_cued_links"
    assert STRONG_POLICY in POLICY_NAMES


@pytest.mark.parametrize(
    "methods, has_cue, expected",
    [
        (["source_field"], True, "strong"),
        (["hf_link"], True, "strong"),
        (["hf_link"], False, "weak"),
        (["phrase"], True, "weak"),  # phrases did not earn trust in Step 5.4
        (["hf_link", "phrase"], True, "strong"),  # merged: the link itself had a cue
    ],
)
def test_edge_strength(methods, has_cue, expected):
    assert edge_strength(candidate(methods, has_cue)) == expected


def test_unknown_policy_fails_loudly():
    with pytest.raises(ValueError):
        keep_candidate(candidate(["hf_link"], True), "nope")


def test_to_edge_rows():
    rows = to_edge_rows([candidate(["source_field"], True), candidate(["hf_link"], False, "b/c")])
    assert rows == [
        {"parent_id": "a/parent", "methods": ["source_field"], "has_cue": True,
         "strength": "strong", "evidence": "line"},
        {"parent_id": "b/c", "methods": ["hf_link"], "has_cue": False,
         "strength": "weak", "evidence": "line"},
    ]
    assert to_edge_rows([]) == []
