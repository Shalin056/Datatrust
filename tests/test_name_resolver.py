"""
test_name_resolver.py — checks name -> ID resolution: known IDs first, then the HF API (faked),
remembering every answer in a cache file; non-ID text and failed lookups (audit L2, M1).

Imports / uses: datatrust/lineage/name_resolver.py, datatrust/collector/hf_client.py,
                tests/conftest.py (FakeResponse, FakeSession)
Used by: pytest
"""

import pytest

from datatrust.collector.hf_client import HFClient
from datatrust.lineage.name_resolver import NameResolver, looks_like_dataset_id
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


# Audit finding L2: text that cannot be a dataset ID is never sent to the API.
@pytest.mark.parametrize(
    "name, expected",
    [
        ("squad", True),
        ("ILSVRC/imagenet-1k", True),
        ("HuggingFaceFW/fineweb-edu", True),
        ("a.b_c-1/x.y", True),
        ("gsm8k (https:/", False),
        ("federal court of australia", False),
        ("a/b/c", False),
        ("owner/", False),
        ("-starts-with-dash", False),
        ("数据集", False),
    ],
)
def test_looks_like_dataset_id(name, expected):
    assert looks_like_dataset_id(name) is expected


def test_non_id_text_is_not_sent_to_the_api():
    session = FakeSession([])  # any API call would fail: there are no answers prepared
    resolver = NameResolver([], client=HFClient(session=session))
    assert resolver.resolve("gsm8k (https:/") is None
    assert session.calls == []
    assert resolver.cache == {}  # nothing wasted in the cache either


# Audit finding M1: a lookup that fails after all retries is skipped and counted, not cached,
# so the run goes on and the next run asks again.
def test_failed_lookup_is_counted_and_retried_next_time(no_sleep):
    session = FakeSession([FakeResponse(503), FakeResponse(200, json_data={"id": "x/y"})])
    resolver = NameResolver([], client=HFClient(session=session, max_retries=1))
    assert resolver.resolve("x/y") is None  # 503 on the only attempt -> gave up
    assert resolver.failed == ["x/y"]
    assert "x/y" not in resolver.cache
    assert resolver.resolve("x/y") == "x/y"  # asked again, and this time it works
