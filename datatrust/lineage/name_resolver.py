"""
name_resolver.py — turns a dataset name written in a card into its current Hugging Face ID.

Cards often use old short names ("squad", "imagenet-1k") or old owner names. The HF API
redirects those to the current ID ("rajpurkar/squad", "ILSVRC/imagenet-1k"), so we ask it —
but only once per name: every answer is saved in a small cache file and reused next time.

Imports / uses: an HFClient from datatrust/collector/hf_client.py (passed in), Python's json
Used by: datatrust/lineage/extract_links.py (through its `resolve` argument), the lineage job later
"""

import json
from pathlib import Path

API_URL = "https://huggingface.co/api/datasets/{name}"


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

    # Finds the current HF ID for a name.
    # Inputs: name — e.g. "squad", "ILSVRC/imagenet-1k", "HuggingFaceFW/fineweb-edu".
    # Returns: the current ID, or None if it does not exist (or we are offline and do not know it).
    def resolve(self, name):
        key = name.strip().lower()
        if not key:
            return None
        if key in self.known:
            return self.known[key]
        if key in self.cache:
            return self.cache[key]
        if self.client is None:
            return None
        self.cache[key] = self._ask_api(name.strip())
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
