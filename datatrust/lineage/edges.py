"""
edges.py — turns parent candidates into lineage EDGES (child -> parent) and decides how much
each edge can be trusted:
  strong  the card's source_datasets field, or a link on a line with a "built from" word
          (rule "field_cued_links", chosen in Step 5.4: precision 0.76 against AI-made labels).
          Only the link's OWN cue counts (link_has_cue) — a phrase's cue never does (audit H1).
  weak    everything else (links without a cue word, names found in sentences)
Strong edges may drive license-conflict warnings; weak edges are only shown as "mentioned".

Plain Python (no Spark), so it is easy to test on Windows.

Imports / uses: nothing outside Python
Used by: datatrust/lineage/evaluate.py (keep_candidate, POLICIES), datatrust/lineage/build_graph.py,
         tests/test_edges.py
"""

# The rule used for strong edges (see docs/lineage_evaluation.md for why).
STRONG_POLICY = "field_cued_links"

# All rules compared in Step 5.4, in the order they were defined. Written down BEFORE looking at
# any result, so the "best" rule cannot be chosen to flatter the numbers.
# uses_phrases says which detector run the rule needs. This is the only list of rules.
POLICIES = {
    "field_only": {"uses_phrases": False},
    "field_cued_links": {"uses_phrases": False},
    "field_all_links": {"uses_phrases": False},
    "field_cued_links_phrases": {"uses_phrases": True},
    "everything": {"uses_phrases": True},
}


# Decides if one candidate counts as a parent under a policy.
# "Cued link" means the LINK's own line has a "built from" word (link_has_cue), not that some
# other mention of the same parent had one — see audit finding H1 in docs/code_audit.md.
# Inputs: candidate — dict from extract_links(); policy — a key of POLICIES.
# Returns: True or False.
def keep_candidate(candidate, policy):
    methods = candidate["methods"]
    from_field = "source_field" in methods
    cued_link = "hf_link" in methods and candidate["link_has_cue"]
    from_link = "hf_link" in methods
    from_phrase = "phrase" in methods
    if policy == "field_only":
        return from_field
    if policy == "field_cued_links":
        return from_field or cued_link
    if policy == "field_all_links":
        return from_field or from_link
    if policy == "field_cued_links_phrases":
        return from_field or cued_link or from_phrase
    if policy == "everything":
        return True
    raise ValueError(f"Unknown policy: {policy}")


# Labels one candidate as a strong or weak edge.
# Inputs: candidate — dict from extract_links().
# Returns: "strong" or "weak".
def edge_strength(candidate):
    return "strong" if keep_candidate(candidate, STRONG_POLICY) else "weak"


# Turns all candidates of one dataset into edge rows (the child ID is added by the caller).
# Inputs: candidates — list from extract_links().
# Returns: list of dicts: parent_id, methods, has_cue, strength, evidence.
def to_edge_rows(candidates):
    return [
        {
            "parent_id": candidate["parent_id"],
            "methods": list(candidate["methods"]),
            "has_cue": bool(candidate["has_cue"]),
            "strength": edge_strength(candidate),
            "evidence": candidate["evidence"],
        }
        for candidate in candidates
    ]
