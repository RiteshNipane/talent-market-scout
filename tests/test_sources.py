"""Cache compatibility and source identity at the tool boundary."""

import json
import os
from pathlib import Path

import pytest
import httpx

from talent_scout.nodes.dedupe import unique_postings
from talent_scout.state import merge_postings
from talent_scout.tools.cache import page_path, save_page, source_page_path
from talent_scout.tools.records import parse_row
from talent_scout.tools.search import audit
from talent_scout.tools.sources.adzuna import AdzunaSource

MARKETS = json.loads((Path(__file__).parent / "fixtures/adzuna_cached_markets.json").read_text())


def unexpected_network(*args: object, **kwargs: object) -> None:
    """Any HTTP attempt breaks the offline contract."""
    pytest.fail("Offline search tried to access the network.")


@pytest.mark.parametrize("market", MARKETS, ids=["bangalore", "austin"])
def test_replay_original_market_cache(tmp_path: Path, market: dict) -> None:
    """Replay a stale page under its original hash without consuming a quota reservation."""
    params = market["query"]
    country = market["country"]
    path = page_path(tmp_path, country, 1, params)
    save_page(path, {"results": market["results"]})
    os.utime(path, (1, 1))
    log = audit(
        params["what"],
        1,
        dict(country=country, where=params["where"], max_days_old=30, distance=10),
    )
    source = AdzunaSource(tmp_path, log, unexpected_network, unexpected_network, offline=True)
    postings = source.search(params["what"].lower(), params["where"].lower(), country, 1)
    assert postings[0].id == f"adzuna:{market['results'][0]['id']}"
    assert log["cache_hit"] and log["http_attempts"] == 0
    assert not (tmp_path / "evaluation.sqlite3").exists()
    with pytest.raises(ValueError, match="No matching cached"):
        source.search(params["what"], params["where"], country, 2)


def test_live_sample_preflight_preserves_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing required source must stop before model setup, fetching, or sample export."""
    import sys
    from scripts import run_sample

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OFFLINE", "0")
    monkeypatch.setattr(sys, "argv", ["run_sample", "clear_data-analyst-bangalore"])
    monkeypatch.setattr(run_sample, "SOURCE_ADAPTERS", {})
    monkeypatch.setattr(run_sample, "build_graph", unexpected_network)
    with pytest.raises(SystemExit) as stopped:
        run_sample.main()
    assert stopped.value.code == 2
    assert not (tmp_path / "samples").exists()


def test_conflicting_ids_and_shared_adverts() -> None:
    """An ID collision can represent different jobs, and a repost can have different IDs."""
    original = parse_row(
        {
            "id": "1",
            "title": "Data Analyst",
            "company": {"display_name": "One"},
            "location": {"display_name": "Austin"},
        }
    )
    repost = original | {"source": "jooble", "id": "jooble:2"}
    other = original | {"source": "jooble", "id": "jooble:1", "company": "Two"}
    assert unique_postings(merge_postings([original], [repost, other])) == [original, other]


def test_rate_limit_preserves_legacy_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Timestamp new attempts while preserving the cumulative count from earlier releases."""
    import sqlite3
    from contextlib import closing
    from talent_scout.tools.cache import remaining_evaluation_calls, reserve_evaluation_call

    monkeypatch.setenv("ADZUNA_CALL_LIMIT", "25")
    with closing(sqlite3.connect(tmp_path / "evaluation.sqlite3")) as db, db:
        db.execute("CREATE TABLE calls (attempt INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO calls DEFAULT VALUES")
    for stamp in range(5):
        reserve_evaluation_call(tmp_path, now=stamp)
    with pytest.raises(ValueError, match="five attempts per minute"):
        reserve_evaluation_call(tmp_path, now=59)
    assert remaining_evaluation_calls(tmp_path) == 19
    reserve_evaluation_call(tmp_path, now=60)
    assert remaining_evaluation_calls(tmp_path) == 18


def test_cache_namespaces_and_query_normalization(tmp_path: Path) -> None:
    """Normalize text while keeping distinct sources, countries and widening parameters apart."""
    query = MARKETS[0]["query"]
    first = source_page_path(tmp_path, "adzuna", "in", 1, query)
    assert first == source_page_path(
        tmp_path, "adzuna", "IN", 1, query | {"what": " data  ANALYST "}
    )
    assert first != source_page_path(tmp_path, "jooble", "in", 1, query)
    assert first != source_page_path(tmp_path, "adzuna", "in", 1, query | {"distance": 50})


@pytest.mark.parametrize("flag", [True, False], ids=["cli-flag", "environment"])
def test_offline_cli_uses_matching_cache_without_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, flag: bool
) -> None:
    """Both offline switches reach the real graph and export only the requested market."""
    import sys
    from talent_scout import cli, graph
    from talent_scout.tools.search import make_search_tool

    monkeypatch.chdir(tmp_path)
    market = MARKETS[0]
    save_page(page_path(tmp_path, "in", 1, market["query"]), {"results": market["results"]})
    monkeypatch.setenv("JOBS_SOURCE", "adzuna")
    monkeypatch.setenv("OFFLINE", "0" if flag else "1")
    monkeypatch.setattr(httpx.Client, "send", unexpected_network)
    monkeypatch.setattr("talent_scout.llm.candidates", unexpected_network)
    monkeypatch.setattr(graph, "make_search_tool", lambda **kw: make_search_tool(tmp_path, **kw))
    args = ["talent_scout", "Data Analyst, Bangalore"]
    monkeypatch.setattr(sys, "argv", args + (["--offline"] if flag else []))
    cli.main()
    output = capsys.readouterr().out
    assert "OFFLINE REPLAY" in output and "Bangalore" in output
    assert f"adzuna:{market['results'][0]['id']}" in output and "Marlow" not in output
    assert not (tmp_path / "evaluation.sqlite3").exists()
