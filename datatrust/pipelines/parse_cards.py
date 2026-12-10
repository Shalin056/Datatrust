"""
parse_cards.py — reads a dataset's README ("card") and works out which important sections
it has: description, structure, uses, sources, limitations, license, citation.
A section only counts if it has REAL content under it, not an empty template placeholder.

Our section keywords are English. When most headings of a card are in another language we cannot
tell which sections it has, so parse_card() says so (sections_unclear) instead of letting the
card look undocumented (audit finding M3).

This file is plain Python (no Spark), so it is easy to test on Windows.
The Spark cleaning job (Step 4.5) calls parse_card() for every card.

Imports / uses: configs/card_sections.yaml, PyYAML, datatrust/config.py (PROJECT_ROOT)
Used by: datatrust/pipelines/clean_metadata.py (Step 4.5), tests/test_parse_cards.py
"""

import re
import unicodedata

import yaml

from datatrust.config import PROJECT_ROOT

SECTIONS_FILE = PROJECT_ROOT / "configs" / "card_sections.yaml"

# Filler text that means "nobody wrote this section". The first two are what HF's card
# templates (new and old) put in every empty section (231 and 20 of our real cards).
# Written without brackets so they also match after links are turned into plain words.
PLACEHOLDERS = [
    "more information needed",
    "needs more information",
    "tbd",
    "todo",
    "n/a",
    "coming soon",
]
# After removing filler, a section needs at least this many characters to count.
# Kept small on purpose: a License section that just says "MIT" is a real answer.
MIN_SECTION_CHARS = 3

# A Markdown heading: 1–6 "#" signs, a space, then the heading text.
# Example match: "## Dataset Summary" -> level "##", text "Dataset Summary".
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")

# Latin letters, with and without accents (a–z, é, ñ, ế...). A keyword must not touch one of
# these on either side. We don't use \b: it would miss "Citation引用", where Chinese letters
# directly follow the English word.
LATIN_LETTERS = "a-z\u00c0-\u024f\u1e00-\u1eff"
# Invisible characters that only pick an emoji's style ("⚠️" = sign + U+FE0F).
EMOJI_STYLE_MARKS = re.compile("[\ufe00-\ufe0f]")


# Reads configs/card_sections.yaml.
# Inputs: path — the YAML file (defaults to configs/card_sections.yaml).
# Returns: dict like {"license": ["license", "licence", ...], "citation": [...], ...}
#          in the same order as the file (Python dicts keep insertion order).
def load_section_keywords(path=SECTIONS_FILE):
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)["sections"]


# Separates the YAML header (between the first two "---" lines) from the rest of the card.
# Inputs: card_text — the whole README text (may be None).
# Returns: (front_matter, body). front_matter is None if the card has no header.
def split_front_matter(card_text):
    text = card_text or ""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text
    # Find the closing "---", starting from the second line.
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            front_matter = "\n".join(lines[1:index])
            body = "\n".join(lines[index + 1:])
            return front_matter, body
    # Opening "---" but no closing one: treat the whole thing as normal text.
    return None, text


# Splits the card body into sections, one per heading.
# Lines inside ``` code blocks are never treated as headings, because "# comment" lines
# in code examples look exactly like headings (647 of our real cards have them).
# Inputs: body — card text without the YAML header.
# Returns: list of (heading_text, section_text) pairs, in order.
def split_into_sections(body):
    sections = []
    current_heading = None
    current_lines = []
    in_code_block = False

    for line in body.splitlines():
        stripped = line.strip()
        # ``` or ~~~ opens or closes a code block.
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_code_block = not in_code_block

        match = None if in_code_block else HEADING_PATTERN.match(stripped)
        if match:
            # Save the section we were collecting, then start a new one.
            if current_heading is not None:
                sections.append((current_heading, "\n".join(current_lines)))
            current_heading = match.group(2)
            current_lines = []
        elif current_heading is not None:
            current_lines.append(line)

    if current_heading is not None:
        sections.append((current_heading, "\n".join(current_lines)))
    return sections


# Says whether a character is part of a word, in ANY language.
# Unicode gives every character a category: "L..." = letter, "M..." = a mark that belongs to the
# letter before it (Thai and Hindi vowels, for example).
# Inputs: character — one character.
# Returns: True or False.
def is_word_character(character):
    return unicodedata.category(character)[0] in "LM"


# Makes a heading easy to compare: lowercase letters (of every language) and single spaces only.
# "## 📚 1. Citation Information:" -> "citation information";  "2. 许可证" -> "许可证"
# Inputs: heading — raw heading text.
# Returns: cleaned text.
def normalize_heading(heading):
    # NFC writes each accented letter one standard way ("e" + "´" becomes "é").
    text = unicodedata.normalize("NFC", heading.lower())
    text = EMOJI_STYLE_MARKS.sub("", text)
    # Numbers, punctuation, emojis and Markdown signs become spaces; words stay.
    text = "".join(char if is_word_character(char) else " " for char in text)
    return " ".join(text.split())


# Finds which section a heading belongs to.
# Inputs: heading — raw heading text; keywords — from load_section_keywords().
# Returns: section name like "citation", or None if it matches nothing.
def section_for_heading(heading, keywords):
    cleaned = normalize_heading(heading)
    for section_name, words in keywords.items():
        for word in words:
            # Whole words only, so "use" matches "how to use" but not "because".
            pattern = rf"(?<![{LATIN_LETTERS}]){re.escape(word)}(?![{LATIN_LETTERS}])"
            if re.search(pattern, cleaned):
                return section_name
    return None


# Decides whether we cannot judge a card's sections: MORE THAN HALF of its headings match no
# section AND contain non-English letters (许可证, Лицензия, Cấu trúc).
# Limit: headings in a language written with plain a–z letters (like Indonesian) look English.
# Inputs: headings — list of raw heading texts; keywords — from load_section_keywords().
# Returns: True or False.
def headings_are_unclear(headings, keywords):
    unclear = [
        heading for heading in headings
        if section_for_heading(heading, keywords) is None
        and not normalize_heading(heading).isascii()
    ]
    return len(unclear) * 2 > len(headings)


# Decides if a section has real content (not empty, not just filler like "TBD").
# Inputs: text — the text under one heading.
# Returns: True or False.
def has_real_content(text):
    cleaned = (text or "").lower()
    # Hidden HTML comments (<!-- ... -->) are not visible content, so drop them.
    cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.DOTALL)
    # Markdown links "[words](address)" -> keep only "words". Without this, HF's template
    # text "[More Information Needed](https://github.com/...)" counted as real content
    # because of the letters in the address.
    cleaned = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cleaned)
    for placeholder in PLACEHOLDERS:
        cleaned = cleaned.replace(placeholder, "")
    # Ignore leftover punctuation/spaces, e.g. "[More Information Needed]." leaves ".".
    # isalnum() knows the letters and digits of every language, so Chinese text counts too.
    letters_and_digits = [char for char in cleaned if char.isalnum()]
    return len(letters_and_digits) >= MIN_SECTION_CHARS


# The main function: analyses one card.
# Inputs: card_text — the whole README text (may be None); keywords — from
#         load_section_keywords().
# Returns: dict with
#   has_front_matter   True if the card starts with a YAML header
#   word_count         number of words in the body (rough size of the documentation)
#   sections_found     sorted list of section names with real content, e.g. ["citation", ...]
#   section_texts      dict section name -> its text (several headings are joined together)
#   empty_sections     sorted list of sections that exist but were left empty/placeholder
#   sections_unclear   True if most headings are in another language, so a section that is not
#                      in sections_found may still be there
def parse_card(card_text, keywords):
    front_matter, body = split_front_matter(card_text)
    section_texts = {}
    empty_sections = set()

    sections = split_into_sections(body)
    for heading, text in sections:
        section_name = section_for_heading(heading, keywords)
        if section_name is None:
            continue
        if has_real_content(text):
            # Several headings can map to one section (e.g. "Source Data" and
            # "Dataset Creation" are both "sources"), so we join their texts.
            previous = section_texts.get(section_name, "")
            section_texts[section_name] = (previous + "\n" + text).strip()
        else:
            empty_sections.add(section_name)

    # A section that is empty under one heading but filled under another is NOT empty.
    empty_sections -= set(section_texts)

    return {
        "has_front_matter": front_matter is not None,
        "word_count": len(body.split()),
        "sections_found": sorted(section_texts),
        "section_texts": section_texts,
        "empty_sections": sorted(empty_sections),
        "sections_unclear": headings_are_unclear([heading for heading, _ in sections], keywords),
    }
