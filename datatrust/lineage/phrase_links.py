"""
phrase_links.py — finds parent datasets that a README names in a SENTENCE, without a link:
  "XQuAD is a translated version of SQuAD"   -> rajpurkar/squad
  "a filtered version of the MultiLegalPile"  -> the MultiLegalPile dataset we know

How it stays careful:
  1. it only looks at the few words RIGHT AFTER a "built from" phrase (phrase_cues in the rules);
  2. it only accepts words that exactly match the name of a dataset we KNOW (the name index);
  3. names that are ordinary words ("data", "code", "math") are never matched.

Plain Python, no network.

Imports / uses: configs/lineage_rules.yaml (through rules from extract_links.load_lineage_rules)
Used by: datatrust/lineage/extract_links.py (parents_from_phrases), tests/test_phrase_links.py
"""

import re

CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
# Words that may come before a name without being part of it ("the SQuAD dataset").
LEADING_WORDS = {"the", "a", "an", "our", "their", "its", "original"}
# Words that join several names: "SQuAD, NewsQA and TriviaQA" (a comma becomes its own word).
JOINING_WORDS = {"and", "or", "&", "+", "plus", ","}
# Words that may follow a name: "the SQuAD dataset and ...".
NAME_TAIL_WORDS = {"dataset", "datasets", "corpus", "benchmark", "data"}
# A sentence ends at . ! ? ; or a line break — a name after that belongs to another sentence.
SENTENCE_END = re.compile(r"[.!?;]\s|\n")
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MAX_NAME_WORDS = 5


# Squeezes a name into a comparison key: lowercase letters and digits only.
# "CoNLL-2003" -> "conll2003", "the-stack-v2" -> "thestackv2",
# "Natural Questions" -> "naturalquestions"
# Inputs: text — a name or a few words.
# Returns: the key (may be "").
def name_key(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


# Decides if a key is safe to match from free text.
# Long enough, or short but mixing letters and digits ("c4", "gsm8k" pass; "qa" does not).
# Inputs: key — from name_key(); rules — from load_lineage_rules().
# Returns: True or False.
def is_matchable(key, rules):
    if key in rules["generic_names"] or key in rules["raw_source_names"]:
        return False
    has_letter = any(char.isalpha() for char in key)
    has_digit = any(char.isdigit() for char in key)
    return len(key) >= 4 or (len(key) >= 2 and has_letter and has_digit)


# Builds the name index: key of a dataset's NAME (the part after "owner/") -> its full ID.
# When several datasets share a name, the most-downloaded one wins (usually the original).
# Inputs: datasets — list of (dataset_id, downloads); rules — from load_lineage_rules().
# Returns: dict key -> dataset_id.
def build_name_index(datasets, rules):
    best = {}
    for dataset_id, downloads in datasets:
        key = name_key(dataset_id.split("/")[-1])
        if not is_matchable(key, rules):
            continue
        if key not in best or (downloads or 0) > best[key][1]:
            best[key] = (dataset_id, downloads or 0)
    return {key: dataset_id for key, (dataset_id, _) in best.items()}


# Splits text after a cue into words, stopping at the end of the sentence.
# Inputs: text — the characters right after the cue; window — max number of words.
# Returns: list of words (punctuation around words removed, inner dashes/dots kept).
def window_words(text, window):
    sentence = SENTENCE_END.split(text, maxsplit=1)[0]
    # Markdown links "[SQuAD](https://...)" -> just their words "SQuAD".
    sentence = MARKDOWN_LINK.sub(r"\1", sentence)
    words = []
    for raw_word in sentence.split():
        # Drop punctuation around a word ("SQuAD," "C4." "**MATH**"); inner dots stay ("v1.1").
        word = raw_word.strip("[](){}*_`\"',:.!?;")
        if word.startswith("http"):
            break  # a link starts here; links are handled in Step 5.2
        if word:
            words.append(word)
        # Keep commas as their own "word", so lists like "SQuAD, NewsQA" can be read.
        if raw_word.endswith(","):
            words.append(",")
        if len(words) >= window:
            break
    return words


# Says whether words look like a NAME rather than ordinary lowercase words.
# Dataset names are written like names: "SQuAD", "MMMU", "C4", "gsm8k", "The Pile".
# Plain lowercase words ("multiple", "various", "language") are rejected, which stops
# matches with datasets that happen to be named after ordinary words.
# Inputs: words — the words of a possible name.
# Returns: True if at least one character is a capital letter or a digit.
def looks_like_name(words):
    return any(char.isupper() or char.isdigit() for word in words for char in word)


# Finds the longest known dataset name that starts exactly at `position`.
# Inputs: words — list of words; position — where the name must start; name_index.
# Returns: (dataset_id, number_of_words) or (None, 0).
def longest_name_at(words, position, name_index):
    for size in range(min(MAX_NAME_WORDS, len(words) - position), 0, -1):
        group = words[position:position + size]
        if "," in group:
            continue  # a comma separates names; it is never part of one
        key = name_key("".join(group))
        if key in name_index and looks_like_name(group):
            return name_index[key], size
    return None, 0


# Reads dataset names that come RIGHT AFTER the cue: "based on the SQuAD, NewsQA and TriviaQA".
# Rules: a name must come first (after optional "the"/"a"...); a further name only counts after
# a joining word ("and", ",", "+"). Anything else ends the reading. So
# "based on our quality indicators" and "version of gsm8k math reasoning" stop early.
# Inputs: words — from window_words(); name_index — from build_name_index().
# Returns: list of matched dataset IDs, in reading order, without repeats.
def match_names(words, name_index):
    found = []
    position = 0
    expect_name = True
    while position < len(words):
        word = words[position].lower()
        if expect_name and word in LEADING_WORDS:
            position += 1
            continue
        if found and word in JOINING_WORDS:
            expect_name = True
            position += 1
            continue
        if not expect_name:
            break
        dataset_id, size = longest_name_at(words, position, name_index)
        if dataset_id is None:
            break
        if dataset_id not in found:
            found.append(dataset_id)
        position += size
        expect_name = False
        # Allow a trailing "dataset"/"corpus"/"benchmark" word after a name.
        while position < len(words) and words[position].lower() in NAME_TAIL_WORDS:
            position += 1
    return found


# The main function: parent IDs named after "built from" phrases in a README.
# Inputs: card_text — README; self_id — this dataset (never its own parent);
#         name_index — from build_name_index(); rules — from load_lineage_rules().
# Returns: list of (parent_id, sentence_text) pairs.
def find_phrase_mentions(card_text, self_id, name_index, rules):
    text = CODE_BLOCK.sub(" ", card_text or "")
    cue_pattern = r"\b(" + "|".join(re.escape(cue) for cue in rules["phrase_cues"]) + r")\b"
    mentions = []
    for match in re.finditer(cue_pattern, text, flags=re.IGNORECASE):
        after = text[match.end():match.end() + 300]
        words = window_words(after, rules["phrase_window_words"])
        for parent_id in match_names(words, name_index):
            if parent_id.lower() != self_id.lower():
                evidence = match.group(0) + " " + " ".join(words)
                mentions.append((parent_id, evidence))
    return mentions
