"""Offline diagnostics, secret redaction, exporter refusal, and India-only enforcement tests."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command

from scripts.run_sample import export_sample
from talent_scout.config import MAX_LIVE_CALLS_PER_RUN
from talent_scout.graph import build_graph
from talent_scout.offline import FixtureModel
from talent_scout.schemas import ParsedRequest
from talent_scout.tools.cache import (
    remaining_evaluation_calls,
    remaining_source_calls,
    reserve_source_call,
    save_page,
    source_page_path,
)
from talent_scout.tools.search import make_search_tool


class RawResponse:
    """Minimal HTTP response exposing raw status, text, and JSON body."""

    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text or (json.dumps(payload) if payload is not None else "")

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("Invalid JSON")
        return self._payload


def _run_india_graph(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    post,
    get=None,
    credentials: dict[str, str],
    thread_id: str = "in-diag",
) -> dict:
    """Execute one ambiguous India->Hyderabad graph run with injected HTTP transports."""
    monkeypatch.setenv("JOBS_SOURCE", "jooble")
    monkeypatch.setenv("OFFLINE", "0")
    for k, v in credentials.items():
        monkeypatch.setenv(k, v)

    def default_get(url: str, **kwargs: object) -> RawResponse:
        return RawResponse(200, {"results": []})

    tool = make_search_tool(
        tmp_path,
        get=get or default_get,
        post=post,
        sleep=lambda _: None,
        credentials=credentials,
        offline=False,
    )
    graph = build_graph(model=FixtureModel(), search=tool)
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 150}
    paused = graph.invoke({"raw_request": "Engineer, India"}, config)
    assert paused["__interrupt__"]
    return graph.invoke(Command(resume=["software engineer", "Hyderabad"]), config)


def _assert_no_secrets(secrets: list[str], *blobs: str) -> None:
    """Fail if any raw or URL-encoded secret appears in logs, files, or console output."""
    for blob in blobs:
        for secret in secrets:
            assert secret not in blob
            assert quote(secret, safe="") not in blob


@pytest.mark.parametrize(
    ("scenario", "expected_outcome", "expected_status", "expected_fragment"),
    [
        ("403", "http_error", 403, "403"),
        ("empty", "empty", 200, "Jooble returned no jobs"),
        ("timeout", "timeout", None, "ReadTimeout"),
        ("location_rejected", "http_error", 400, "Location 'Hyderabad' rejected"),
        ("budget", "budget", None, "budget exhausted"),
    ],
)
def test_india_failure_diagnostics_and_incomplete_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    scenario: str,
    expected_outcome: str,
    expected_status: int | None,
    expected_fragment: str,
) -> None:
    """Record sanitized attempt diagnostics and export INCOMPLETE files when sample check fails."""
    in_key = "in-key-SECRET-98765/=+value"
    adzuna_id = "adz-id-SECRET-111"
    adzuna_key = "adz-key-SECRET-222"
    creds = {
        "JOOBLE_INDIA_API_KEY": in_key,
        "ADZUNA_APP_ID": adzuna_id,
        "ADZUNA_APP_KEY": adzuna_key,
        "app_id": adzuna_id,
        "app_key": adzuna_key,
    }
    thread_id = f"diag-{scenario}"

    if scenario == "budget":
        for _ in range(MAX_LIVE_CALLS_PER_RUN):
            reserve_source_call(tmp_path, thread_id, "jooble")

    def post(url: str, **kwargs: object) -> RawResponse:
        if scenario == "403":
            return RawResponse(
                403,
                text=f"Forbidden for https://in.jooble.org/api/{in_key} token={in_key}",
            )
        if scenario == "empty":
            return RawResponse(200, {"totalCount": 0, "jobs": []})
        if scenario == "timeout":
            raise httpx.ReadTimeout(f"Timed out calling https://in.jooble.org/api/{in_key}")
        if scenario == "location_rejected":
            long_pad = "x" * 240
            return RawResponse(
                400,
                text=f"Location 'Hyderabad' rejected for {in_key} {long_pad}",
            )
        raise AssertionError(f"Unexpected HTTP call for {scenario}")

    def get(url: str, **kwargs: object) -> RawResponse:
        return RawResponse(
            403,
            text=f"Adzuna denied app_id={adzuna_id} app_key={adzuna_key}",
        )

    result = _run_india_graph(
        tmp_path,
        monkeypatch,
        post=post,
        get=get,
        credentials=creds,
        thread_id=thread_id,
    )
    first_page = result["fetch_log"][0]
    jooble_attempts = [a for a in first_page["attempts"] if a["source"] == "jooble"]
    assert jooble_attempts
    attempt = jooble_attempts[0]
    assert attempt["key_label"] == "jooble_in"
    assert attempt["page"] == 1
    assert attempt["outcome"] == expected_outcome
    assert attempt["http_status"] == expected_status
    assert len(attempt["error_body"]) <= 200
    assert attempt["fallback_target"] == "adzuna"
    assert attempt["duration_ms"] >= 0
    if expected_outcome == "empty":
        assert attempt["result_count"] == 0
    if scenario == "location_rejected":
        assert expected_fragment in attempt["error_body"]

    target = tmp_path / "samples" / "ambiguous_engineer-india"
    with pytest.raises(SystemExit, match="INCOMPLETE"):
        export_sample("ambiguous_engineer-india", result, {}, target, credentials=creds)

    captured = capsys.readouterr()
    terminal = captured.out + captured.err
    run_log_md = (target / "run_log.md").read_text(encoding="utf8")
    fetch_log_json = (target / "fetch_log.json").read_text(encoding="utf8")
    payload = json.loads(fetch_log_json)

    assert payload["status"] == "INCOMPLETE"
    assert "INCOMPLETE" in run_log_md
    assert "jooble_in" in terminal
    assert expected_outcome in terminal
    assert expected_fragment in terminal or expected_fragment in run_log_md
    assert not (target / "brief.json").exists()
    _assert_no_secrets([in_key, adzuna_id, adzuna_key], terminal, run_log_md, fetch_log_json)


def test_exporter_prints_no_configured_secrets_and_refuses_cache_only_jooble(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    """Fail if any configured provider key appears in captured output, and reject cache-only runs."""
    secrets = {
        "JOOBLE_API_KEY": "secret-jooble-us-XYZ",
        "JOOBLE_INDIA_API_KEY": "secret-jooble-in-XYZ",
        "ADZUNA_APP_ID": "secret-adzuna-id-XYZ",
        "ADZUNA_APP_KEY": "secret-adzuna-key-XYZ",
        "GEMINI_API_KEY": "secret-gemini-XYZ",
        "GROQ_API_KEY": "secret-groq-XYZ",
        "NVIDIA_API_KEY": "secret-nvidia-XYZ",
    }
    for k, v in secrets.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("JOBS_SOURCE", "jooble")
    monkeypatch.setenv("OFFLINE", "0")

    params = {"keywords": "Data Analyst", "location": "Bangalore", "page": 1}
    save_page(
        source_page_path(tmp_path, "jooble", "in", 1, params),
        {
            "results": [
                {
                    "id": 99,
                    "title": "Data Analyst",
                    "company": "Acme",
                    "location": "Bangalore",
                    "snippet": "SQL and Python",
                    "salary": "8-12 LPA",
                    "updated": "2026-12-01",
                }
            ]
        },
    )
    tool = make_search_tool(
        tmp_path,
        get=lambda *a, **kw: pytest.fail("No Adzuna call expected"),
        post=lambda *a, **kw: pytest.fail("No live Jooble call expected"),
        credentials=secrets,
        offline=False,
    )
    state = {
        "search_plan": {
            "title_variants": ["Data Analyst"],
            "country": "in",
            "where": "Bangalore",
            "max_days_old": 30,
            "distance": 10,
        },
        "postings": [],
        "messages": [],
    }
    _, artifact = tool.func(
        title="Data Analyst",
        page=1,
        state=state,
        config={"configurable": {"thread_id": "cache-only"}},
    )
    fake_result = {
        "fetch_log": [artifact["log"]],
        "errors": [
            f"Leak check https://in.jooble.org/api/{secrets['JOOBLE_INDIA_API_KEY']} {secrets['GEMINI_API_KEY']}"
        ],
        "market_stats": {"analysed": 1},
        "qa_pairs": [],
    }
    target = tmp_path / "samples" / "clear_data-analyst-bangalore"
    with pytest.raises(SystemExit, match="INCOMPLETE"):
        export_sample("clear_data-analyst-bangalore", fake_result, {}, target, credentials=secrets)

    captured = capsys.readouterr()
    terminal = captured.out + captured.err
    run_log_md = (target / "run_log.md").read_text(encoding="utf8")
    fetch_log_json = (target / "fetch_log.json").read_text(encoding="utf8")
    assert "cache only" in terminal.lower() or "0 live" in terminal.lower()
    _assert_no_secrets(list(secrets.values()), terminal, run_log_md, fetch_log_json)


def test_valid_sample_export_saves_redacted_posting_audit_data(tmp_path: Path) -> None:
    """Keep enough source evidence to audit counts while dropping unnecessary fields."""
    key = "jooble-sample-secret-98765"
    posting = {
        "id": "jooble:sample",
        "source": "jooble",
        "title": "Data Analyst",
        "company": "Acme",
        "location": "Bangalore",
        "description": f"SQL and Python; accidental token {key}",
        "salary_min": 100_000,
        "internal_note": "not exported",
    }
    page = {
        "source": "jooble",
        "title": "Data Analyst",
        "page": 1,
        "raw": 1,
        "http_attempts": 1,
        "posting_ids": [posting["id"]],
        "query": {"keywords": "Data Analyst", "location": "Bangalore", "page": 1},
    }
    result = {
        "fetch_log": [page],
        "errors": [],
        "market_stats": {"analysed": 1},
        "qa_pairs": [],
        "postings": [posting],
        "brief": {"summary": "Sample"},
        "brief_markdown": "# Sample",
        "model_calls": [],
    }
    target = tmp_path / "samples" / "clear_data-analyst-bangalore"

    export_sample(
        "clear_data-analyst-bangalore",
        result,
        {},
        target,
        credentials={"JOOBLE_INDIA_API_KEY": key},
    )

    saved = json.loads((target / "brief.json").read_text(encoding="utf8"))
    assert saved["source_postings"] == [
        {
            "id": "jooble:sample",
            "source": "jooble",
            "title": "Data Analyst",
            "company": "Acme",
            "location": "Bangalore",
            "description": "SQL and Python; accidental token [REDACTED]",
        }
    ]
    assert saved["fetch_pages"][0]["posting_ids"] == ["jooble:sample"]
    assert "internal_note" not in str(saved)
    assert key not in str(saved)


def test_per_run_live_call_cap_is_enforced_per_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exhausting Jooble's per-run allowance leaves Adzuna's per-run allowance intact without leaking workspace quota."""
    monkeypatch.setenv("ADZUNA_CALL_LIMIT", "25")
    run_id = "per-source-cap"
    for _ in range(MAX_LIVE_CALLS_PER_RUN):
        reserve_source_call(tmp_path, run_id, "jooble")
    assert remaining_source_calls(tmp_path, run_id, "jooble") == 0
    assert remaining_source_calls(tmp_path, run_id, "adzuna") == MAX_LIVE_CALLS_PER_RUN
    with pytest.raises(ValueError, match="Jooble per-run live-call budget exhausted"):
        reserve_source_call(tmp_path, run_id, "jooble")

    for i in range(MAX_LIVE_CALLS_PER_RUN):
        reserve_source_call(tmp_path, run_id, "adzuna", now=i * 60.0)
    assert remaining_source_calls(tmp_path, run_id, "adzuna") == 0
    before = remaining_evaluation_calls(tmp_path)
    with pytest.raises(ValueError, match="Adzuna per-run live-call budget exhausted"):
        reserve_source_call(tmp_path, run_id, "adzuna", now=9999.0)
    assert remaining_evaluation_calls(tmp_path) == before


def test_unsupported_market_clarifies_and_skips_search_if_unresolved(tmp_path: Path) -> None:
    """Unknown markets prompt for a supported country and skip fetching if unresolved."""

    class NonIndia(FixtureModel):
        def with_structured_output(self, schema: type) -> RunnableLambda:
            if schema is ParsedRequest:
                return RunnableLambda(
                    lambda _: ParsedRequest(
                        role="Software Engineer",
                        location="Austin",
                        country="zz",
                        location_scope="city",
                    )
                )
            return super().with_structured_output(schema)

    tool = make_search_tool(
        tmp_path,
        get=lambda *a, **kw: pytest.fail("Non-India request must not hit Adzuna"),
        post=lambda *a, **kw: pytest.fail("Non-India request must not hit Jooble"),
        offline=False,
    )
    graph = build_graph(model=NonIndia(), search=tool)
    config = {"configurable": {"thread_id": "non-india"}, "recursion_limit": 150}
    paused = graph.invoke({"raw_request": "Software Engineer in Austin, Texas"}, config)
    assert paused["__interrupt__"]
    assert "supported country" in paused["__interrupt__"][0].value["questions"][0]
    done = graph.invoke(Command(resume=["idk"]), config)
    assert not done["fetch_log"]
    assert done["errors"]
