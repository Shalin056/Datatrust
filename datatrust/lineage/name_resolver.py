"""
name_resolver.py — turns a dataset name written in a card into its current Hugging Face ID.

Cards often use old short names ("squad", "imagenet-1k") or old owner names. The HF API
redirects those to the current ID ("rajpurkar/squad", "ILSVRC/imagenet-1k"), so we ask it —
but only once per name: every answer is saved in a small cache file and reused next time.

Two safety rules (audit findings M1 and L2 in docs/code_audit.md):
- Only text SHAPED like an HF ID ("squad", "owner/name") is sent to the API. Text such as
  "gsm8k (https:/" or "federal court of australia" can never be a dataset ID, so asking is wasted.
- If the API still fails after all retries, that one name is skipped and counted, NOT cached
  (so the next run asks again) — one bad name must not stop the whole run.

Imports / uses: an HFClient from datatrust/collector/hf_client.py (passed in), Python's json, re
Used by: datatrust/lineage/extract_links.py (through its `resolve` argument), the lineage job later
"""

import json
import re
from pathlib import Path

from datatrust.collector.hf_client import HFClientError

API_URL = "https://huggingface.co/api/datasets/{name}"

# What an HF dataset ID looks like: "name" (old style) or "owner/name". Each part starts with a
# letter or digit, then letters, digits, "_", "-" or ".". re.ASCII keeps \w to plain a-z, 0-9, _.
DATASET_ID_PATTERN = re.compile(r"[A-Za-z0-9][\w.-]*(/[A-Za-z0-9][\w.-]*)?", re.ASCII)


# Checks whether a text could be an HF dataset ID at all.
# Inputs: name — any text, e.g. "squad", "ILSVRC/imagenet-1k", "gsm8k (https:/".
# Returns: True if it has the shape of an ID, False otherwise.
def looks_like_dataset_id(name):
    return DATASET_ID_PATTERN.fullmatch(name.strip()) is not None


class NameResolver:
    # Sets up the resolver.
    # Inputs: known_ids — dataset IDs we already have (used first, no network needed);
    #         client — an HFClient, or None to work offline (unknown names then stay unknown);
    #         cache_path — JSON file to remember answers in, or None for no cache file.
    # Returns: nothing (builds the object).
    def __init__(self, known_ids, client=None, cache_path=None):
        # HF IDs are case-insensitive, so we compare in lowercase but return the real spelling.
        self.known = {dataset_id.lower(): dataset_id for dataset_id in known_ids}
        self.client = client
        self.cache_path = Path(cache_path) if cache_path else None
        self.cache = self._load_cache()
        # Names the API could not answer in this run (after all retries); not cached.
        self.failed = []

    # Finds the current HF ID for a name.
    # Inputs: name — e.g. "squad", "ILSVRC/imagenet-1k", "HuggingFaceFW/fineweb-edu".
    # Returns: the current ID, or None if it does not exist, is not shaped like an ID,
    #          could not be looked up this time, or we are offline and do not know it.
    def resolve(self, name):
        key = name.strip().lower()
        if not key:
            return None
        if key in self.known:
            return self.known[key]
        if key in self.cache:
            return self.cache[key]
        if self.client is None or not looks_like_dataset_id(key):
            return None
        try:
            self.cache[key] = self._ask_api(name.strip())
        except HFClientError:
            self.failed.append(name.strip())
            return None
        return self.cache[key]

    # Asks the HF API about one name. 401/404 mean "no such public dataset".
    # Inputs: name — the name to look up.
    # Returns: the ID HF answers with, or None.
    def _ask_api(self, name):
        response = self.client.get(API_URL.format(name=name))
        if response.status_code != 200:
            return None
        return response.json().get("id")

    # Writes the cache to disk so the next run does not ask the API again.
    # Inputs: none.
    # Returns: nothing.
    def save(self):
        if self.cache_path is None:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.cache_path, "w", encoding="utf-8") as file:
            json.dump(self.cache, file, indent=1, sort_keys=True)

    # Reads the cache file if it exists. A broken file is ignored (it is only a speed-up).
    # Inputs: none.
    # Returns: dict name -> ID (or None for "not found").
    def _load_cache(self):
        if self.cache_path is None or not self.cache_path.exists():
            return {}
        try:
            with open(self.cache_path, encoding="utf-8") as file:
                return json.load(file)
        except (json.JSONDecodeError, OSError):
            return {}
