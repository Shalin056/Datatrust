"""
test_run_collect.py — checks the command-line options of the collect command
(audit L1: --limit must be a whole number above 0).

Imports / uses: datatrust/collector/run_collect.py
Used by: pytest
"""

import pytest

from datatrust.collector.run_collect import parse_args


def test_limit_is_read():
    assert parse_args(["--limit", "50"]).limit == 50
    assert parse_args([]).limit is None  # not given: the settings file decides


@pytest.mark.parametrize("bad", ["0", "-5", "ten", "2.5"])
def test_bad_limit_stops_with_a_message(bad, capsys):
    with pytest.raises(SystemExit):
        parse_args(["--limit", bad])
    assert "--limit must be" in capsys.readouterr().err
