"""
test_name_resolver.py — checks name -> ID resolution: known IDs first, then the HF API (faked),
remembering every answer in a cache file.

Imports / uses: datatrust/lineage/name_resolver.py, datatrust/collector/hf_client.py,
                tests/conftest.py (FakeResponse, FakeSession)
Used by: pytest
"""

from datatrust.collector.hf_client import HFClient
from datatrust.lineage.name_resolver import NameResolver
from tests.conftest import FakeResponse, FakeSession


def test_known_ids_need_no_network():
    resolver = NameResolver(["rajpurkar/squad"])
    assert resolver.resolve("RAJPURKAR/squad") == "rajpurkar/squad"


def test_offline_unknown_name_is_none():
    assert NameResolver([]).resolve("squad") is None


def test_api_redirect_is_used_and_cached(tmp_path):
    session = FakeSession([FakeResponse(200, json_data={"id": "rajpurkar/squad"})])
    cache = tmp_path / "names.json"
    resolver = NameResolver([], client=HFClient(session=session), cache_path=cache)
    assert resolver.resolve("squad") == "rajpurkar/squad"
    assert resolver.resolve("squad") == "rajpurkar/squad"
    assert len(session.calls) == 1  # second answer came from memory
    assert session.calls[0]["url"].endswith("/api/datasets/squad")

    resolver.save()
    reloaded = NameResolver([], client=None, cache_path=cache)
    assert reloaded.resolve("squad") == "rajpurkar/squad"  # from the file, no client needed


def test_missing_dataset_is_remembered_as_none():
    session = FakeSession([FakeResponse(404)])
    resolver = NameResolver([], client=HFClient(session=session))
    assert resolver.resolve("ghost/none") is None
    assert resolver.resolve("ghost/none") is None
    assert len(session.calls) == 1


def test_broken_cache_file_is_ignored(tmp_path):
    cache = tmp_path / "names.json"
    cache.write_text("{not json", encoding="utf-8")
    assert NameResolver([], cache_path=cache).resolve("squad") is None


def test_blank_name():
    assert NameResolver(["a/b"]).resolve("  ") is None
