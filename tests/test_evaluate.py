"""
test_evaluate.py — checks the grading maths (precision, recall, F1) and the policy rules,
using tiny hand-made examples (no files, no network).

Imports / uses: datatrust/lineage/evaluate.py
Used by: pytest
"""

import pytest

from datatrust.collector.hf_client import HFClient
from datatrust.lineage import evaluate
from datatrust.lineage.evaluate import (
    POLICIES,
    keep_candidate,
    list_errors,
    load_gold,
    normalize_gold,
    predicted_parents,
    read_cards,
    safe_divide,
    score,
)
from tests.conftest import FakeSession, write_tiny_collection


# Builds one candidate like extract_links() returns.
def candidate(parent_id, methods, has_cue):
    return {"parent_id": parent_id, "methods": methods, "evidence": "", "has_cue": has_cue,
            "link_has_cue": "hf_link" in methods and has_cue}


FIELD = candidate("a/field", ["source_field"], True)
CUED_LINK = candidate("a/cued", ["hf_link"], True)
PLAIN_LINK = candidate("a/plain", ["hf_link"], False)
PHRASE = candidate("a/phrase", ["phrase"], True)
ALL = [FIELD, CUED_LINK, PLAIN_LINK, PHRASE]


@pytest.mark.parametrize(
    "policy, expected",
    [
        ("field_only", {"a/field"}),
        ("field_cued_links", {"a/field", "a/cued"}),
        ("field_all_links", {"a/field", "a/cued", "a/plain"}),
        ("field_cued_links_phrases", {"a/field", "a/cued", "a/phrase"}),
        ("everything", {"a/field", "a/cued", "a/plain", "a/phrase"}),
    ],
)
def test_policies_keep_the_right_candidates(policy, expected):
    assert predicted_parents({"x/y": ALL}, policy) == {"x/y": expected}


def test_every_policy_is_handled():
    for policy in POLICIES:
        keep_candidate(FIELD, policy)  # must not raise
    with pytest.raises(ValueError):
        keep_candidate(FIELD, "made_up_policy")


def test_score_counts_tp_fp_fn():
    gold = {"d1": {"p1", "p2"}, "d2": set()}
    predicted = {"d1": {"p1", "p3"}, "d2": {"p4"}}
    result = score(gold, predicted)
    assert (result["tp"], result["fp"], result["fn"]) == (1, 2, 1)
    assert result["precision"] == pytest.approx(1 / 3)
    assert result["recall"] == pytest.approx(1 / 2)
    assert result["f1"] == pytest.approx(0.4)
    assert result["false_alarm_datasets"] == 1
    assert result["no_parent_datasets"] == 1


def test_perfect_and_empty_scores():
    assert score({"d": {"p"}}, {"d": {"p"}})["f1"] == 1.0
    # Nothing predicted and nothing labeled: no division by zero.
    assert score({"d": set()}, {})["precision"] == 0.0
    assert safe_divide(1, 0) == 0.0


def test_ids_are_compared_case_insensitively():
    found = {"d": [candidate("Rajpurkar/SQuAD", ["source_field"], True)]}
    predicted = predicted_parents(found, "field_only")
    assert score({"d": {"rajpurkar/squad"}}, predicted)["tp"] == 1


def test_normalize_gold_follows_renames():
    renames = {"ptx0/photo-concept-bucket": "bghira/photo-concept-bucket"}
    gold = {"d": {"ptx0/photo-concept-bucket", "deleted/gone"}}
    normalized = normalize_gold(gold, lambda name: renames.get(name))
    # Renamed IDs follow the rename; IDs that no longer resolve stay as written.
    assert normalized == {"d": {"bghira/photo-concept-bucket", "deleted/gone"}}


def test_list_errors():
    wrong, missed = list_errors({"d": {"p1", "p2"}}, {"d": {"p1", "p3"}})
    assert wrong == [("d", "p3")]
    assert missed == [("d", "p2")]


def test_load_gold(tmp_path):
    path = tmp_path / "gold.csv"
    path.write_text(
        "dataset_id,true_parents,confidence\n"
        "a/x,Rajpurkar/SQuAD; allenai/c4,sure\n"
        "a/y,none,unsure\n"
        "a/z,,sure\n",
        encoding="utf-8",
    )
    assert load_gold(path) == {"a/x": {"rajpurkar/squad", "allenai/c4"}, "a/y": set()}
    assert load_gold(path, only_sure=True) == {"a/x": {"rajpurkar/squad", "allenai/c4"}}


def test_read_cards_skips_errors_and_keeps_newest(tmp_path):
    path = tmp_path / "cards.jsonl"
    path.write_text(
        '{"dataset_id": "a/x", "status": "ok", "card_text": "old"}\n'
        '{"dataset_id": "a/x", "status": "ok", "card_text": "new"}\n'
        '{"dataset_id": "b/y", "status": "ok", "card_text": "kept"}\n'
        '{"dataset_id": "b/y", "status": "error", "card_text": null}\n'
        '{"dataset_id": "c/z", "status": "ok", "card_text": "not wanted"}\n',
        encoding="utf-8",
    )
    assert read_cards(path, {"a/x", "b/y"}) == {"a/x": "new", "b/y": "kept"}


# The whole grading run on the tiny collection. Labels: kid/a was built from mom/nc; kid/b has no
# parent, but its README links to mom/nc, so the "all links" rule gets that one wrong.
def test_main_grades_the_detector(monkeypatch, fake_project, capsys):
    root = fake_project(evaluate)
    write_tiny_collection(root)
    # No answers prepared: any API call would fail the test.
    monkeypatch.setattr(evaluate, "HFClient", lambda token: HFClient(session=FakeSession([])))
    labels = root / evaluate.GOLD_FILE
    labels.parent.mkdir(parents=True)
    labels.write_text("dataset_id,true_parents,confidence\nkid/a,mom/nc,sure\nkid/b,none,unsure\n",
                      encoding="utf-8")

    assert evaluate.main(["--errors", "--policy", "field_all_links"]) == 0
    printed = capsys.readouterr().out
    assert "WRONG   kid/b -> mom/nc" in printed
    assert "MISSED" not in printed
    # First table: policy, TP, FP, FN.
    rows = {line.split()[0]: line.split()[1:4] for line in printed.splitlines()[:8] if line}
    assert rows["field_cued_links"] == ["1", "0", "0"]
    assert rows["field_all_links"] == ["1", "1", "0"]
