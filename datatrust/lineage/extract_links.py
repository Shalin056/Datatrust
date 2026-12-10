"""
extract_links.py — finds candidate PARENT datasets of one dataset from three signals:
  1. the card's source_datasets field        e.g. "extended|squad" -> rajpurkar/squad
  2. huggingface.co (or hf.co) links         e.g. ".../bigcode/the-stack" -> bigcode/the-stack
  3. names in sentences (Step 5.3)           e.g. "translated version of SQuAD" -> rajpurkar/squad

Every candidate records HOW it was found (method), the line it came from (evidence), and whether
that line contains a "built from" word (has_cue). This step only COLLECTS candidates; Step 5.4
measures which ones to trust, against the labels in data/labels/lineage_gold.csv.

Plain Python (no Spark, no network): names are turned into IDs by a `resolve` function passed in
(in real runs that is NameResolver.resolve; in tests a simple dictionary).

Imports / uses: configs/lineage_rules.yaml, PyYAML, datatrust/config.py (PROJECT_ROOT),
                datatrust/lineage/phrase_links.py (signal 3)
Used by: tests/test_extract_links.py; later the lineage evaluation (5.4) and graph job (5.5)
"""

import re

import yaml

from datatrust.config import PROJECT_ROOT
from datatrust.lineage.phrase_links import find_phrase_mentions

RULES_FILE = PROJECT_ROOT / "configs" / "lineage_rules.yaml"
EVIDENCE_CHARS = 200

# huggingface.co/datasets/<owner>[/<name>] — the name part is optional because old links use
# short names ("huggingface.co/datasets/squad_v2"). hf.co is HF's own short address (audit L3).
HF_LINK = re.compile(
    r"(?:huggingface|\bhf)\.co/datasets/([A-Za-z0-9][\w.\-]*)(?:/([A-Za-z0-9][\w.\-]*))?"
)
# Words that can follow <owner>/<name> in a link path or replace the name in a short link.
LINK_PATH_WORDS = {"resolve", "blob", "tree", "raw", "viewer", "discussions", "commits", "commit"}
CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)


# Reads configs/lineage_rules.yaml and lowercases every list for easy comparison.
# Inputs: path — the rules file.
# Returns: dict: lists (skip_source_values, skip_source_prefixes, raw_source_names,
#          reserved_link_owners, cue_phrases, phrase_cues, generic_names) and
#          numbers (phrase_window_words) kept as they are.
def load_lineage_rules(path=RULES_FILE):
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    rules = {}
    for key, value in raw.items():
        if isinstance(value, list):
            rules[key] = [str(item).lower() for item in value]
        else:
            rules[key] = value
    return rules


# Turns one source_datasets value into a dataset name to resolve, or None if it names no parent.
# "extended|squad" -> "squad";
# "HuggingFaceFW/fineweb-edu/sample-350BT" -> "HuggingFaceFW/fineweb-edu";
# "original", "extended|other-nist", "wikipedia" -> None.
# Inputs: value — one entry of the field; rules — from load_lineage_rules().
# Returns: a name, or None.
def name_from_source_value(value, rules):
    name = str(value).strip().split("|")[-1].strip()
    lowered = name.lower()
    if not name or lowered in rules["skip_source_values"]:
        return None
    if any(lowered.startswith(prefix) for prefix in rules["skip_source_prefixes"]):
        return None
    if lowered in rules["raw_source_names"]:
        return None
    # Keep only "owner/name" when a path inside the dataset is given.
    return "/".join(name.split("/")[:2])


# Says whether a line of text contains a "built from" word.
# Inputs: line — text; rules — from load_lineage_rules().
# Returns: True or False.
def has_cue(line, rules):
    lowered = line.lower()
    return any(phrase in lowered for phrase in rules["cue_phrases"])


# Makes one candidate record.
# Inputs: parent_id — resolved ID; method — "source_field" or "hf_link"; evidence — text;
#         cue — True/False.
# Returns: dict.
def make_candidate(parent_id, method, evidence, cue):
    return {
        "parent_id": parent_id,
        "method": method,
        "evidence": " ".join(str(evidence).split())[:EVIDENCE_CHARS],
        "has_cue": cue,
    }


# Signal 1: parents named in the card's source_datasets field.
# The field is the authors' own structured statement, so it always counts as a cue.
# Inputs: source_values — list from the card header; self_id — this dataset's ID;
#         resolve — function name -> ID or None; rules — from load_lineage_rules().
# Returns: list of candidates.
def parents_from_source_field(source_values, self_id, resolve, rules):
    candidates = []
    for value in source_values or []:
        name = name_from_source_value(value, rules)
        parent_id = resolve(name) if name else None
        if parent_id and parent_id.lower() != self_id.lower():
            evidence = f"source_datasets: {value}"
            candidates.append(make_candidate(parent_id, "source_field", evidence, True))
    return candidates


# Turns the two captured parts of a link into a name to resolve.
# Inputs: owner, name — regex groups (name may be None); rules — from load_lineage_rules().
# Returns: "owner/name", a short name, or None for HF pages that are not datasets.
def name_from_link(owner, name, rules):
    if owner.lower() in rules["reserved_link_owners"]:
        return None
    # A sentence ending right after a link leaves a dot: ".../S2R-HDR-2." -> "S2R-HDR-2".
    owner = owner.rstrip(".")
    if name is None or name.lower() in LINK_PATH_WORDS:
        return owner
    return f"{owner}/{name.rstrip('.')}"


# Signal 2: links to other HF datasets anywhere in the README (outside code blocks).
# Inputs: card_text — README text; self_id — this dataset's ID; resolve — name -> ID function;
#         rules — from load_lineage_rules().
# Returns: list of candidates (one per line and parent; duplicates are merged later).
def parents_from_hf_links(card_text, self_id, resolve, rules):
    # Code examples usually load THIS dataset ("load_dataset(...)"), not a parent.
    text = CODE_BLOCK.sub(" ", card_text or "")
    candidates = []
    for line in text.splitlines():
        for match in HF_LINK.finditer(line):
            name = name_from_link(match.group(1), match.group(2), rules)
            parent_id = resolve(name) if name else None
            # Resolving also catches renamed owners: an old name of THIS dataset resolves to self.
            if parent_id and parent_id.lower() != self_id.lower():
                candidates.append(make_candidate(parent_id, "hf_link", line, has_cue(line, rules)))
    return candidates


# Merges candidates that point to the same parent: keeps the first evidence and joins methods.
# Two cue flags are kept, because they mean different things:
#   has_cue       ANY mention had a "built from" word (shown to people as context)
#   link_has_cue  a LINK's own line had one — the only cue the strong rule may use.
# (Audit finding H1: with one shared flag, a phrase's cue made an uncued link look "cued".)
# Inputs: candidates — list from the signal functions.
# Returns: list with one entry per parent, sorted by parent_id.
def merge_candidates(candidates):
    merged = {}
    for candidate in candidates:
        key = candidate["parent_id"].lower()
        link_cue = candidate["method"] == "hf_link" and candidate["has_cue"]
        if key not in merged:
            merged[key] = dict(candidate, methods=[candidate["method"]], link_has_cue=link_cue)
            continue
        entry = merged[key]
        if candidate["method"] not in entry["methods"]:
            entry["methods"].append(candidate["method"])
        entry["has_cue"] = entry["has_cue"] or candidate["has_cue"]
        entry["link_has_cue"] = entry["link_has_cue"] or link_cue
    for entry in merged.values():
        entry["methods"] = sorted(entry["methods"])
        del entry["method"]
    return sorted(merged.values(), key=lambda entry: entry["parent_id"].lower())


# Signal 3 (Step 5.3): parents named in sentences after a "built from" phrase, without a link.
# A cue phrase is required to find them at all, so has_cue is always True.
# Inputs: card_text — README; self_id — this dataset; name_index — from
#         phrase_links.build_name_index(); rules — from load_lineage_rules().
# Returns: list of candidates.
def parents_from_phrases(card_text, self_id, name_index, rules):
    mentions = find_phrase_mentions(card_text, self_id, name_index, rules)
    return [make_candidate(parent_id, "phrase", evidence, True) for parent_id, evidence in mentions]


# The main function: all parent candidates for one dataset.
# Inputs: self_id — this dataset's ID; source_values — its source_datasets field;
#         card_text — its README; resolve — name -> ID function; rules — load_lineage_rules();
#         name_index — from phrase_links.build_name_index(), or None to skip signal 3.
# Returns: list of dicts with parent_id, methods, evidence, has_cue, link_has_cue.
def extract_links(self_id, source_values, card_text, resolve, rules, name_index=None):
    candidates = parents_from_source_field(source_values, self_id, resolve, rules)
    candidates += parents_from_hf_links(card_text, self_id, resolve, rules)
    if name_index is not None:
        candidates += parents_from_phrases(card_text, self_id, name_index, rules)
    return merge_candidates(candidates)
