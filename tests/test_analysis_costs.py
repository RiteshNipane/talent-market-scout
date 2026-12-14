"""Offline checks for smaller analysis inputs, posting reuse and run limits."""

import json
from uuid import uuid4

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.runnables import RunnableLambda

from talent_scout import llm
from talent_scout.llm import TokenUsageCapture
from talent_scout.config import analysis_cap
from talent_scout.model_usage import format_token_usage_table
from talent_scout.nodes.analyze_batch import analyze_batch, analysis_evidence
from talent_scout.nodes.aggregate import aggregate
from talent_scout.prompts import PROMPT_VERSIONS
from talent_scout.routing import route_after_dedupe
from talent_scout.schemas import BatchAnalysis, PostingAnalysis
from talent_scout.tools.diagnostics import format_run_log


class AnalysisChat:
    def __init__(self) -> None:
        self.calls = 0
        self.last_payload = None

    def with_structured_output(self, schema):
        def respond(messages):
            self.calls += 1
            payload = json.loads(messages[-1][1])
            self.last_payload = payload
            return schema(
                batch_id=payload["batch_id"],
                results=[
                    PostingAnalysis(id=row["id"], is_relevant=True) for row in payload["postings"]
                ],
            )

        return RunnableLambda(respond)


def task(rows, role="Data Analyst", batch_id="batch-1"):
    return {
        "batch_id": batch_id,
        "scope": {"role": role, "title_variants": [role]},
        "rows": rows,
    }


def posting(posting_id="posting-1", title="Data Analyst", description="x" * 900):
    return {
        "id": posting_id,
        "title": title,
        "company": "Acme",
        "location": "Mumbai",
        "description": description,
        "created": "2026-12-01",
    }


def model_for(chat):
    return llm.get_model(
        "analyze_batch", schema=BatchAnalysis, providers=[("fake", "analysis-small", chat)]
    )


def test_posting_cache_skips_model_and_keys_role_and_prompt_version(monkeypatch) -> None:
    monkeypatch.setenv("LLM_CACHE", "0")
    chat = AnalysisChat()
    model = model_for(chat)
    rows = [posting(title="Senior Data Analyst")]

    analyze_batch(task(rows), model)
    cached = analyze_batch(task(rows, batch_id="different-batch"), model)
    analyze_batch(task(rows, role="Senior Data Analyst"), model)
    monkeypatch.setitem(PROMPT_VERSIONS, "analyze_batch", "v-next")
    analyze_batch(task(rows, role="Senior Data Analyst"), model)

    assert chat.calls == 3
    assert cached["model_calls"][0]["provider"] == "posting_cache"
    assert cached["model_calls"][0]["cache_hits"] == 1
    assert cached["model_calls"][0]["calls"] == 0


def test_analysis_payload_trims_snippet_and_excludes_unlisted_fields(monkeypatch) -> None:
    monkeypatch.setenv("SNIPPET_MAX_CHARS", "37")
    row = posting() | {"raw_json": {"ignored": True}, "salary": "ignored"}

    chat = AnalysisChat()
    analyze_batch(task([row]), model_for(chat))
    payload = analysis_evidence([row], 37)

    assert set(payload[0]) == {"id", "title", "company", "location", "snippet"}
    assert len(payload[0]["snippet"]) == 37
    assert len(chat.last_payload["postings"][0]["snippet"]) == 37


def test_title_prefilter_counts_dropped_rows(monkeypatch) -> None:
    chat = AnalysisChat()
    result = analyze_batch(task([posting(), posting("chef-1", "Chef")]), model_for(chat))

    assert len(chat.last_payload["postings"]) == 1
    assert "Title filter dropped 1 postings" in result["run_notes"][0]
    assert [row["id"] for row in result["batch_analyses"][0]["results"]] == ["posting-1"]


def test_title_prefilter_can_be_disabled(monkeypatch) -> None:
    monkeypatch.setenv("ANALYZE_ONLY_TITLE_MATCHES", "0")
    chat = AnalysisChat()

    analyze_batch(task([posting(), posting("chef-1", "Chef")]), model_for(chat))

    assert len(chat.last_payload["postings"]) == 2


def test_analysis_cap_is_500_or_60_in_dev_mode(monkeypatch) -> None:
    monkeypatch.setenv("MAX_ANALYSED_POSTINGS", "500")
    monkeypatch.setenv("DEV_MODE", "0")
    assert analysis_cap() == 500
    monkeypatch.setenv("DEV_MODE", "1")
    assert analysis_cap() == 60


def test_dev_cap_dispatches_no_more_than_60(monkeypatch) -> None:
    monkeypatch.setenv("DEV_MODE", "1")
    state = {
        "relevant": [posting(str(index)) for index in range(100)],
        "search_plan": {"min_relevant": 1, "title_variants": ["Data Analyst"]},
        "parsed_request": {"role": "Data Analyst"},
        "retry_count": 0,
    }

    sends = route_after_dedupe(state)

    assert sum(len(send.arg["rows"]) for send in sends) == 60


def test_token_budget_marks_aggregate_thin_with_reason(monkeypatch) -> None:
    monkeypatch.setenv("MAX_TOKENS_PER_RUN", "100")
    state = {
        "search_plan": {
            "country": "in",
            "title_variants": [],
            "target_postings": 100,
            "min_relevant": 30,
        },
        "parsed_request": {"role": "Data Analyst", "location": "Mumbai", "currency": ""},
        "relevant": [],
        "batch_analyses": [],
        "unique_count": 0,
        "fetch_log": [],
        "model_calls": [{"input_tokens": 70, "output_tokens": 30}],
    }

    result = aggregate(state)

    assert result["thin_data"] is True
    assert any("Token budget reached (100/100)" in note for note in result["run_notes"])


def test_cache_hits_are_reported_in_run_notes(monkeypatch) -> None:
    monkeypatch.setenv("MAX_TOKENS_PER_RUN", "0")
    state = {
        "search_plan": {
            "country": "in",
            "title_variants": [],
            "target_postings": 100,
            "min_relevant": 30,
        },
        "parsed_request": {"role": "Data Analyst", "location": "Mumbai", "currency": ""},
        "relevant": [],
        "batch_analyses": [],
        "unique_count": 0,
        "fetch_log": [],
        "model_calls": [
            {"node": "intake", "provider": "gemini", "model": "lite", "cache_hit": True}
        ],
    }

    result = aggregate(state)

    assert any("Cache hits by node: intake=1" in note for note in result["run_notes"])


def test_usage_table_is_in_cli_ready_format_and_every_run_log() -> None:
    receipts = [
        {
            "node": "intake",
            "provider": "gemini",
            "model": "flash-lite",
            "calls": 1,
            "input_tokens": 20,
            "output_tokens": 4,
            "cache_hit": False,
        },
        {
            "node": "intake",
            "provider": "gemini",
            "model": "flash-lite",
            "calls": 0,
            "cache_hit": True,
        },
    ]

    table = format_token_usage_table(receipts)
    log = format_run_log([], model_calls=receipts)

    assert "Provider / model" in table and "Input tokens" in table and "Cache hits" in table
    assert "| intake | gemini / flash-lite | 1 | 20 | 4 | 1 |" in table
    assert "## Model token usage" in log and table in log


def test_model_callback_captures_per_call_tokens() -> None:
    capture = TokenUsageCapture()
    run_id = uuid4()
    capture.on_chat_model_start({}, [[]], run_id=run_id)
    capture.on_llm_start({}, ["unused fallback event"], run_id=run_id)
    capture.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content="ok",
                            usage_metadata={
                                "input_tokens": 12,
                                "output_tokens": 3,
                                "total_tokens": 15,
                            },
                        )
                    )
                ]
            ]
        ),
        run_id=uuid4(),
    )

    assert capture.receipt() == {"calls": 1, "input_tokens": 12, "output_tokens": 3}


def test_token_budget_stops_batch_dispatch(monkeypatch) -> None:
    monkeypatch.setenv("MAX_TOKENS_PER_RUN", "100")
    state = {
        "relevant": [posting()],
        "search_plan": {"min_relevant": 1, "title_variants": ["Data Analyst"]},
        "retry_count": 0,
        "model_calls": [{"input_tokens": 70, "output_tokens": 30}],
    }

    assert route_after_dedupe(state) == "aggregate"
