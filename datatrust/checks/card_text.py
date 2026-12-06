"""
card_text.py — turns a README card into "shingles" (runs of 5 words) so two cards can be compared,
and measures how alike two cards are (Jaccard similarity). Step 5.7a.

  card text ──► clean_for_compare() ──► words_of() ──► shingles() ──► jaccard(a, b)
               (drop front matter,      (lowercase    (5 words      (shared / all,
                comments, URLs, tags)    words)        in a row)      0.0 – 1.0)

This is the plain-Python REFERENCE version. The Spark job (duplicates.py, Step 5.7b) does the same
cleaning with Spark's own functions, using the SAME patterns from this file, and its tests check
that both give the same words — the same "two engines, one answer" idea as Step 5.6b.

Imports / uses: configs/duplicate_rules.yaml, PyYAML, datatrust/config.py
Used by: datatrust/checks/duplicates.py (5.7b), tests/test_card_text.py
"""

import re

import yaml

from datatrust.config import PROJECT_ROOT

RULES_FILE = PROJECT_ROOT / "configs" / "duplicate_rules.yaml"

# Parts of a card that are removed before comparing (each is replaced by a space).
# Written so they mean the same in Python and in Java (Spark's regex engine).
CLEAN_PATTERNS = [
    # YAML front matter at the very top (tags, license, configs) — machine settings, not text.
    ("front_matter", r"(?s)\A\s*---\r?\n.*?\r?\n---"),
    # Hidden HTML comments (template instructions).
    ("html_comment", r"(?s)<!--.*?-->"),
    # Web links: a copy often points to different URLs but has the same sentences.
    ("url", r"https?://\S+"),
    # HTML tags like <img ...> or <br>.
    ("html_tag", r"<[^>]+>"),
]

# A "word" = letters or numbers in ANY language (so Chinese or Arabic cards still have words).
# "_" splits words: "load_dataset" -> "load", "dataset".
# Python's [^\W_] means "any Unicode letter (L) or number (N)". Java's (?U)\w means something a bit
# different (it also counts emoji modifiers like the invisible U+FE0F in ⚠️, and not "²"), which made
# 324 real cards differ in Step 5.7b. So Java gets the categories spelled out: [\p{L}\p{N}].
WORD_PATTERN_PYTHON = r"[^\W_]+"
WORD_PATTERN_JAVA = r"[\p{L}\p{N}]+"


# Reads configs/duplicate_rules.yaml and checks the numbers make sense.
# Inputs: path — the rules file.
# Returns: dict of settings (see the YAML file for what each one means).
def load_duplicate_rules(path=RULES_FILE):
    with open(path, encoding="utf-8") as file:
        rules = yaml.safe_load(file)
    for name in ("shingle_words", "min_shingles", "num_hash_tables"):
        if not isinstance(rules.get(name), int) or rules[name] < 1:
            raise ValueError(f"{name} in {path} must be a whole number of at least 1")
    for name in ("boilerplate_card_share", "keep_jaccard", "duplicate_jaccard"):
        if not 0 < rules.get(name, -1) <= 1:
            raise ValueError(f"{name} in {path} must be between 0 and 1")
    if rules["keep_jaccard"] > rules["duplicate_jaccard"]:
        raise ValueError(f"keep_jaccard must not be above duplicate_jaccard in {path}")
    return rules


# Removes the parts of a card that should not count when comparing, and lowercases it.
# Inputs: card_text — the full README text (may be None).
# Returns: cleaned, lowercase text ("" if there was no card).
def clean_for_compare(card_text):
    text = card_text or ""
    for _name, pattern in CLEAN_PATTERNS:
        text = re.sub(pattern, " ", text)
    return text.lower()


# Splits cleaned text into words.
# Inputs: text — from clean_for_compare().
# Returns: list of words, in order.
def words_of(text):
    return re.findall(WORD_PATTERN_PYTHON, text)


# Makes the shingles of a card: every run of `size` words in a row, joined by spaces.
# Inputs: words — from words_of(); size — words per shingle (shingle_words in the rules).
# Returns: sorted list of UNIQUE shingles ([] if there are fewer than `size` words).
def shingles(words, size):
    runs = {" ".join(words[i:i + size]) for i in range(len(words) - size + 1)}
    return sorted(runs)


# Measures how alike two cards are: shared shingles divided by all shingles of both.
# Inputs: first, second — shingle lists (or sets).
# Returns: a number from 0.0 (nothing shared) to 1.0 (the same); 0.0 if both are empty.
def jaccard(first, second):
    first, second = set(first), set(second)
    union = first | second
    if not union:
        return 0.0
    return len(first & second) / len(union)


# The whole chain for one card: clean -> words -> shingles.
# Inputs: card_text — README text; size — words per shingle.
# Returns: sorted list of unique shingles.
def card_shingles(card_text, size):
    return shingles(words_of(clean_for_compare(card_text)), size)
