from langchain_core.runnables import Runnable, RunnableConfig
from .. import config as cfg
from ..brief_facts import baseline
from ..llm import structured
from ..render import render
from ..schemas import MarketBrief, Metadata, RunNotes
from ..state import ScoutState


def write_brief(state: ScoutState, config: RunnableConfig, model: Runnable) -> dict:
    """Give the writer computed evidence, then fill every count from authoritative rows."""
    stats = state["market_stats"]
    truth = baseline(stats)
    payload = {
        "computed_brief": truth.model_dump(exclude_none=True),
        "indicators": {k: v for k, v in stats.items() if k != "ledger"},
        "allowed_titles": [stats["role"], *stats["allowed_titles"]],
    }
    notes = list(state["run_notes"])
    receipts = []
    try:
        draft, receipt = structured(
            model,
            MarketBrief,
            "Write a 2-3 sentence summary, then volume, pay "
            "and skill insights in that order. Keep each field's computed numbers and units. "
            "Choose a supported title and give the computed demand-side outlook in one line. "
            "Leave metadata and run_notes null. Use only the supplied statistics.",
            payload,
        )
        receipts.append(receipt)
        truth.summary = draft.summary
        truth.outlook = draft.outlook
        truth.recommendations.job_title = draft.recommendations.job_title
        for authoritative, prose in zip(truth.insights, draft.insights, strict=True):
            authoritative.text = prose.text
    except Exception as exc:
        notes.append(
            f"Writer exhausted its available providers ({type(exc).__name__}). Used the deterministic brief."
        )
    truth.run_notes = report_notes(state, notes)
    truth.metadata = report_metadata(state, config, receipts)
    brief = truth.model_dump()
    return {
        "brief": brief,
        "brief_json": truth.model_dump_json(),
        "model_calls": receipts,
        **render({"brief": brief, "market_stats": stats}),
    }


def report_notes(state: ScoutState, notes: list[str]) -> RunNotes:
    """Keep the input, widening decisions and evidence denominators visible."""
    stats = state["market_stats"]
    return RunNotes(
        questions_asked=[p["question"] for p in state["qa_pairs"]],
        answers_given=[p["answer"] for p in state["qa_pairs"]],
        postings_fetched=sum(p["raw"] for p in state["fetch_log"]),
        postings_unique=state["unique_count"],
        postings_analysed=stats["analysed"],
        retries_used=state.get("retry_count", 0),
        assumptions=notes,
        cache_hits=sum(p["cache_hit"] for p in state["fetch_log"]),
        sources=[p.get("source", "adzuna") for p in state["fetch_log"]],
        live_calls=sum(p.get("http_attempts", 0) for p in state["fetch_log"]),
        calls_remaining=(
            state["fetch_log"][-1].get("calls_remaining", {}) if state["fetch_log"] else {}
        ),
        errors=state["errors"],
    )


def report_metadata(state: ScoutState, config: RunnableConfig, receipts: list[dict]) -> Metadata:
    """Record every distinct serving model per node, including parallel fallback workers."""
    stats = state["market_stats"]
    models = {}
    for r in state["model_calls"] + receipts:
        models.setdefault(r["node"], set()).add(f"{r['provider']}/{r['model']}")
    return Metadata(
        run_id=config["configurable"]["thread_id"],
        timestamp=stats["timestamp"],
        models={node: ", ".join(sorted(names)) for node, names in models.items()},
        thresholds={
            "high_n": cfg.HIGH_N,
            "medium_n": cfg.MEDIUM_N,
            "high_coverage": cfg.HIGH_COVERAGE,
            "medium_coverage": cfg.MEDIUM_COVERAGE,
        },
    )
