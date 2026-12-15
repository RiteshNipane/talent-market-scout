"""Writer provider failures are reproducible offline and safe to put in run logs."""

import json

import httpx
import pytest
from langchain_core.runnables import RunnableLambda

from talent_scout import llm
from talent_scout.brief_facts import baseline
from talent_scout.nodes.write_brief import write_brief
from talent_scout.schemas import HiringOutlook, MarketBrief


def report_state() -> dict:
    """Provide enough computed facts for a deterministic one-posting report."""
    stats = {
        "timestamp": "2026-12-15T00:00:00+00:00",
        "role": "Data Analyst",
        "location": "Pune",
        "allowed_titles": ["Data Analyst"],
        "target": 100,
        "thin": True,
        "relevant": 1,
        "analysed": 1,
        "capped": 0,
        "unanalysed": 0,
        "n_disclosed": 0,
        "disclosure_pct": 0,
        "salary_band": None,
        "skills": [],
        "skill_breadth": 0,
        "ledger": [{"seniority": "mid"}],
        "recent_pct": {"7": 0, "14": 0, "30": 0},
        "recent_ids": {"7": [], "14": [], "30": []},
        "dated": 1,
        "top_three_pct": 0,
        "employer_count": 0,
        "known_employers_n": 0,
        "evidence_ids": {"relevant": [], "disclosed": [], "top_three": []},
    }
    return {
        "market_stats": stats,
        "search_plan": {"country": "in"},
        "parsed_request": {"location": "Pune"},
        "run_notes": [],
        "model_calls": [],
        "qa_pairs": [],
        "fetch_log": [],
        "unique_count": 1,
        "errors": [],
    }


class FakeChat:
    """Return or raise one scripted result through the same structured-output path."""

    def __init__(self, action) -> None:
        self.action = action

    def with_structured_output(self, _schema, **_kwargs) -> RunnableLambda:
        return RunnableLambda(self.action)


def provider_action(kind: str):
    if kind == "missing_key":

        def fail(_messages):
            raise RuntimeError("API key missing PRIVATE_SECRET https://provider.invalid")

        return fail
    if kind == "invalid_model":

        def fail(_messages):
            raise RuntimeError("Model not found: https://provider.invalid/SECRET")

        return fail
    if kind == "schema":
        return lambda _messages: {}
    if kind == "numeric_guard":

        def respond(messages):
            payload = json.loads(messages[-1][1])
            outlook = HiringOutlook.model_validate(payload["signals"]["suggested"])
            draft = baseline(payload["market_stats"], outlook).model_dump()
            draft["summary"] = "The search returned 999 relevant postings. Evidence is thin."
            return draft

        return respond
    if kind == "quota":

        def fail(_messages):
            request = httpx.Request("POST", "https://provider.invalid/SECRET")
            response = httpx.Response(429, request=request)
            raise httpx.HTTPStatusError(
                "quota URL https://provider.invalid/SECRET", request=request, response=response
            )

        return fail
    raise AssertionError(kind)


def valid_fallback(messages):
    payload = json.loads(messages[-1][1])
    outlook = HiringOutlook.model_validate(payload["signals"]["suggested"])
    return baseline(payload["market_stats"], outlook).model_dump()


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("missing_key", "missing key"),
        ("invalid_model", "model not found"),
        ("schema", "schema validation failed"),
        ("numeric_guard", "numeric-guard rejection"),
        ("quota", "429 quota"),
    ],
)
def test_writer_logs_sanitized_provider_failures_and_falls_back(
    monkeypatch: pytest.MonkeyPatch, kind: str, expected: str
) -> None:
    monkeypatch.setattr(llm, "llm_cache_enabled", lambda: False)
    monkeypatch.setattr(llm, "MODEL_ATTEMPTS", 1)
    state = report_state()
    model = llm.get_model(
        "write_brief",
        schema=MarketBrief,
        providers=[
            ("gemini", "fake-writer", FakeChat(provider_action(kind))),
            ("groq", "fake-fallback", FakeChat(valid_fallback)),
        ],
    )

    result = write_brief(state, {"configurable": {"thread_id": "writer-test"}}, model)

    failures = [call for call in result["model_calls"] if call.get("failed")]
    assert len(failures) == 1
    assert failures[0]["provider"] == "gemini"
    assert failures[0]["model"] == "fake-writer"
    assert failures[0]["error_message"] == expected
    assert expected in " ".join(result["brief"]["run_notes"]["assumptions"])
    serialized = json.dumps(result)
    assert "PRIVATE_SECRET" not in serialized
    assert "provider.invalid" not in serialized
    assert "://" not in serialized


def test_writer_when_all_providers_fail_retains_each_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm, "llm_cache_enabled", lambda: False)
    state = report_state()
    model = llm.get_model(
        "write_brief",
        schema=MarketBrief,
        providers=[
            ("gemini", "first-model", FakeChat(provider_action("missing_key"))),
            ("groq", "second-model", FakeChat(provider_action("quota"))),
        ],
    )

    result = write_brief(state, {"configurable": {"thread_id": "writer-failed"}}, model)

    failures = [call for call in result["model_calls"] if call.get("failed")]
    assert [call["provider"] for call in failures] == ["gemini", "groq"]
    assert any("missing key" in note for note in result["brief"]["run_notes"]["assumptions"])
    assert any("429 quota" in note for note in result["brief"]["run_notes"]["assumptions"])
    assert "deterministic brief" in " ".join(result["brief"]["run_notes"]["assumptions"])
