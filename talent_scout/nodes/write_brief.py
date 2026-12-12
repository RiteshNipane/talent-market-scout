from langchain_core.runnables import Runnable, RunnableConfig
from .. import config as cfg
from ..brief_facts import baseline
from ..outlook import signals, suggested_outlook
from ..prompts import WRITE_BRIEF
from ..llm import structured
from ..render import render
from ..schemas import MarketBrief, Metadata, RunNotes
from ..state import ScoutState


def write_brief(state: ScoutState, config: RunnableConfig, model: Runnable) -> dict:
    """Give the writer computed evidence, then fill every count from authoritative rows."""
    stats = state["market_stats"]
    pack = signals(stats)
    outlook = suggested_outlook(stats, pack)
    truth = baseline(stats, outlook)
    notes = list(state["run_notes"])
    if any(call["provider"] == "fixture" for call in state["model_calls"]):
        notes.append(
            "Offline rehearsal using a scripted model. Extraction and narrative are fixture outputs."
        )
    # The writer receives small supporting ID samples and no raw listing text or full ledger.
    indicators = {
        k: v for k, v in stats.items() if k not in {"ledger", "evidence_ids", "recent_ids"}
    }
    for group in ("evidence_ids", "recent_ids"):
        indicators[group] = {k: ids[:5] for k, ids in stats[group].items()}
    payload = {
        "market_stats": indicators,
        "signals": pack | {"suggested": outlook.model_dump()},
        "run_notes": report_notes(state, notes).model_dump(),
    }
    receipts = []
    try:
        draft, receipt = structured(
            model,
            MarketBrief,
            WRITE_BRIEF,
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
        postings_relevant=stats["relevant"],
        postings_capped=stats["capped"],
        postings_unanalysed=stats["unanalysed"],
        retries_used=state.get("retry_count", 0),
        assumptions=notes,
        cache_hits=sum(p["cache_hit"] for p in state["fetch_log"]),
        sources_used=list(dict.fromkeys(p.get("source", "adzuna") for p in state["fetch_log"])),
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
        provider_and_model_per_node={
            node: ", ".join(sorted(names)) for node, names in models.items()
        },
        thresholds={
            "high_n": cfg.HIGH_N,
            "medium_n": cfg.MEDIUM_N,
            "high_coverage": cfg.HIGH_COVERAGE,
            "medium_coverage": cfg.MEDIUM_COVERAGE,
        },
    )
