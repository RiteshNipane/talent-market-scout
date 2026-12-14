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
from talent_scout.tools.search import audit, make_search_tool
from talent_scout.tools.sources.adzuna import AdzunaSource
from talent_scout.tools.sources.jooble import JoobleSource, parse_jooble_job
from talent_scout.tools.sources.salary import parse_salary

MARKETS = json.loads((Path(__file__).parent / "fixtures/adzuna_cached_markets.json").read_text())


def unexpected_network(*args: object, **kwargs: object) -> None:
    """Any HTTP attempt breaks the offline contract."""
    pytest.fail("Offline search tried to access the network.")


class FakeResponse:
    """Return a fixed provider response without opening a network connection."""

    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self.payload = payload

    def json(self) -> dict:
        return self.payload


def invoke_search(tool, country: str, location: str | None = None) -> tuple[str, dict]:
    """Call the bound tool function with a minimal state snapshot."""
    state = {
        "search_plan": {
            "title_variants": ["Data Analyst"],
            "country": country,
            "where": location or ("Bengaluru" if country == "in" else "Austin"),
            "max_days_old": 30,
            "distance": 10,
        },
        "postings": [],
        "messages": [],
    }
    return tool.func(
        title="Data Analyst",
        page=1,
        state=state,
        config={"configurable": {"thread_id": "test-thread"}},
    )


@pytest.mark.parametrize("market", MARKETS, ids=["bangalore", "hyderabad"])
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
            "location": {"display_name": "Bangalore"},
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


def test_india_routes_to_jooble_india_key_and_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Route India searches to Jooble India with JOOBLE_INDIA_API_KEY."""
    monkeypatch.setenv("JOBS_SOURCE", "auto")
    request = {}

    def post(url: str, **kwargs: object) -> FakeResponse:
        request.update(url=url, **kwargs)
        return FakeResponse(
            200,
            {
                "totalCount": 1,
                "jobs": [
                    {
                        "id": 12,
                        "title": "Data Analyst",
                        "company": "Acme",
                        "location": "Bengaluru",
                        "snippet": "Python and SQL",
                        "salary": "8-12 LPA",
                        "updated": "2026-12-01T00:00:00Z",
                    }
                ],
            },
        )

    tool = make_search_tool(
        tmp_path,
        get=unexpected_network,
        post=post,
        credentials={"JOOBLE_INDIA_API_KEY": "india-secret"},
        reserve=lambda _: None,
    )
    _, artifact = invoke_search(tool, "in", "Bengaluru")
    assert request["url"] == "https://in.jooble.org/api/india-secret"
    assert request["json"] == {"keywords": "Data Analyst", "location": "Bengaluru", "page": 1}
    assert artifact["rows"][0]["id"] == "jooble:12"
    assert artifact["rows"][0]["source"] == "jooble"
    assert artifact["log"]["source"] == "jooble"


@pytest.mark.parametrize(
    ("selection", "country", "location", "endpoint"),
    [
        ("auto", "us", "Austin", "/us/search/1"),
        ("auto", "gb", "London", "/gb/search/1"),
        ("jooble", "us", "Austin", "/us/search/1"),
    ],
)
def test_non_india_market_routes_directly_to_adzuna(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    selection: str,
    country: str,
    location: str,
    endpoint: str,
) -> None:
    """Use Adzuna's country-specific endpoint outside Jooble's India market."""
    monkeypatch.setenv("JOBS_SOURCE", selection)
    requests = []

    def get(url: str, **kwargs: object) -> FakeResponse:
        requests.append((url, kwargs))
        return FakeResponse(200, {"results": []})

    tool = make_search_tool(
        tmp_path,
        get=get,
        post=unexpected_network,
        credentials={"app_id": "fixture", "app_key": "fixture"},
        reserve=lambda _: None,
    )
    _, artifact = invoke_search(tool, country, location)

    assert len(requests) == 1
    assert endpoint in requests[0][0]
    assert requests[0][1]["params"]["where"] == location
    assert artifact["rows"] == []
    assert artifact["log"]["source"] == "adzuna"


def test_unknown_country_is_rejected_without_network(tmp_path: Path) -> None:
    """Reject country codes without a configured Adzuna market before HTTP."""
    tool = make_search_tool(
        tmp_path,
        get=unexpected_network,
        post=unexpected_network,
        credentials={"app_id": "fixture", "app_key": "fixture"},
        reserve=lambda _: None,
    )
    _, artifact = invoke_search(tool, "zz", "Atlantis")
    assert artifact["rows"] == []
    assert "supported country" in artifact["log"]["error"]


def test_adzuna_selection_routes_india_directly_to_adzuna(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use Adzuna India directly when JOBS_SOURCE=adzuna."""
    monkeypatch.setenv("JOBS_SOURCE", "adzuna")
    calls = []

    def get(url: str, **kwargs: object) -> FakeResponse:
        calls.append(url)
        return FakeResponse(
            200,
            {
                "results": [
                    {
                        "id": "in-1",
                        "title": "Data Analyst",
                        "company": {"display_name": "Acme"},
                        "location": {"display_name": "Pune"},
                        "description": "Python and SQL",
                        "created": "2026-12-01",
                    }
                ]
            },
        )

    tool = make_search_tool(
        tmp_path,
        get=get,
        post=unexpected_network,
        credentials={"app_id": "fixture", "app_key": "fixture"},
        reserve=lambda _: None,
    )
    _, artifact = invoke_search(tool, "in", "Pune")
    assert len(calls) == 1 and "/in/search/1" in calls[0]
    assert artifact["rows"][0]["id"] == "adzuna:in-1"
    assert artifact["log"]["source"] == "adzuna"


@pytest.mark.parametrize(
    ("status", "payload", "expected_reason", "expected_attempts"),
    [
        (503, {}, "Jooble HTTP 503", 3),
        (200, {"totalCount": 0, "jobs": []}, "Jooble returned no jobs.", 1),
    ],
)
def test_jooble_failure_or_empty_page_falls_back_to_adzuna(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    payload: dict,
    expected_reason: str,
    expected_attempts: int,
) -> None:
    """Preserve usable results when Jooble is unavailable or has no matching jobs."""
    monkeypatch.setenv("JOBS_SOURCE", "auto")
    adzuna_calls = []
    jooble_calls = []

    def post(url: str, **kwargs: object) -> FakeResponse:
        jooble_calls.append(url)
        return FakeResponse(status, payload)

    def get(url: str, **kwargs: object) -> FakeResponse:
        adzuna_calls.append(kwargs["params"])
        return FakeResponse(200, {"results": []})

    tool = make_search_tool(
        tmp_path,
        get=get,
        post=post,
        sleep=lambda _: None,
        credentials={
            "JOOBLE_INDIA_API_KEY": "india-secret",
            "app_id": "fixture",
            "app_key": "fixture",
        },
        reserve=lambda _: None,
    )
    _, artifact = invoke_search(tool, "in", "Bangalore")
    assert len(adzuna_calls) == 1
    assert adzuna_calls[0]["what"] == "Data Analyst"
    assert "keywords" not in adzuna_calls[0]
    assert artifact["log"]["source"] == "adzuna"
    assert artifact["log"]["fallback_reason"] == expected_reason
    assert len(jooble_calls) == expected_attempts
    assert artifact["log"]["error"] == ""


def test_jooble_cache_is_used_offline_without_a_key(tmp_path: Path) -> None:
    """Replay a Jooble page from its source namespace without requiring credentials."""
    params = {"keywords": "Data Analyst", "location": "Bengaluru", "page": 1}
    save_page(
        source_page_path(tmp_path, "jooble", "in", 1, params),
        {
            "results": [
                {
                    "id": 42,
                    "title": "Data Analyst",
                    "company": "Acme",
                    "location": "Bengaluru",
                    "snippet": "SQL",
                    "salary": "8-12 LPA",
                    "updated": "2026-12-01",
                }
            ]
        },
    )
    log = audit(
        "Data Analyst",
        1,
        dict(country="in", where="Bengaluru", max_days_old=30, distance=10),
    )
    source = JoobleSource(tmp_path, log, post=unexpected_network, offline=True)
    result = source.search("Data Analyst", "Bengaluru", "in", 1)
    assert result[0].id == "jooble:42"
    assert result[0].salary_min == 800000
    assert result[0].salary_max == 1200000
    assert log["cache_hit"] and log["http_attempts"] == 0


def test_auto_fallback_keeps_legacy_adzuna_cache_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fall back to a previously cached Adzuna page before asking for Adzuna credentials."""
    monkeypatch.setenv("JOBS_SOURCE", "auto")
    monkeypatch.delenv("JOOBLE_INDIA_API_KEY", raising=False)
    monkeypatch.delenv("JOOBLE_API_KEY", raising=False)
    cached = MARKETS[0]
    save_page(page_path(tmp_path, "in", 1, cached["query"]), {"results": cached["results"]})
    tool = make_search_tool(
        tmp_path, get=unexpected_network, post=unexpected_network, offline=False
    )
    _, artifact = invoke_search(tool, "in", "Bangalore")
    assert artifact["rows"][0]["id"] == f"adzuna:{cached['results'][0]['id']}"
    assert artifact["log"]["source"] == "adzuna"
    assert artifact["log"]["cache_hit"]
    assert artifact["log"]["http_attempts"] == 0


@pytest.mark.parametrize(
    ("text", "minimum", "maximum", "period", "currency"),
    [
        ("$85k", 85000, 85000, None, "USD"),
        ("$100k - $120k per year", 100000, 120000, "annual", "USD"),
        ("INR 8-12 LPA", 800000, 1200000, "annual", "INR"),
        ("₹20 lakh annually", 2000000, 2000000, "annual", "INR"),
        ("Rs. 2 crores annually", 20000000, 20000000, "annual", "INR"),
        ("£20 per hour", 20, 20, "hourly", "GBP"),
        ("€200/day", 200, 200, "daily", "EUR"),
        ("GBP 5000/month", 5000, 5000, "monthly", "GBP"),
        ("EUR 80k per annum", 80000, 80000, "annual", "EUR"),
        ("Competitive", None, None, None, None),
        ("Negotiable", None, None, None, None),
        ("", None, None, None, None),
    ],
)
def test_salary_parser_uses_only_explicit_numeric_values(
    text: str,
    minimum: float | None,
    maximum: float | None,
    period: str | None,
    currency: str | None,
) -> None:
    """Keep nonnumeric salary claims out of pay statistics and parse common units."""
    parsed = parse_salary(text, "USD" if "$" in text else "INR")
    assert parsed.minimum == minimum
    assert parsed.maximum == maximum
    assert parsed.period == period
    assert parsed.currency == currency


def test_jooble_fields_map_to_source_prefixed_posting() -> None:
    """Preserve the documented Jooble identity, updated time and listed pay evidence."""
    posting = parse_jooble_job(
        {
            "id": 123,
            "title": "Data Analyst",
            "company": "Acme",
            "location": "Bengaluru",
            "snippet": "SQL and Python",
            "salary": "INR 8-12 LPA",
            "updated": "2026-12-01T00:00:00Z",
        },
        "in",
        "Bengaluru",
    )
    assert posting.id == "jooble:123"
    assert posting.created == "2026-12-01T00:00:00Z"
    assert posting.salary_source == "listed" and posting.disclosed
    assert posting.salary_min == 800000 and posting.salary_max == 1200000


def test_sanitized_jooble_fixture_maps_documented_response_fields() -> None:
    """Exercise the parser against the one sanitized live response captured for this adapter."""
    fixture = json.loads((Path(__file__).parent / "fixtures/jooble_sample.json").read_text())
    row = fixture["jobs"][0]
    posting = parse_jooble_job(row, "in", "Bangalore")
    assert posting.id == f"jooble:{row['id']}"
    assert posting.title == row["title"]
    assert posting.company == row["company"]
    assert posting.created == row["updated"]
    assert posting.salary_source == "none"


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
    assert f"adzuna:{market['results'][0]['id']}" in output and "Hyderabad" not in output
    assert not (tmp_path / "evaluation.sqlite3").exists()
