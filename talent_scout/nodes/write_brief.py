from langchain_core.runnables import Runnable, RunnableConfig
from .. import config as cfg
from ..brief_facts import baseline
from ..outlook import signals, suggested_outlook
from ..prompts import WRITE_BRIEF
from ..llm import structured
from ..model_usage import token_total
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
    unsupported_market = state["search_plan"]["country"] not in cfg.COUNTRY_CURRENCY
    token_cap = cfg.max_tokens_per_run()
    token_budget_hit = bool(token_cap and token_total(state["model_calls"]) >= token_cap)
    if unsupported_market or token_budget_hit:
        if token_budget_hit:
            notes.append(f"Writer skipped at the {token_cap} token soft budget.")
        if unsupported_market:
            location = state["parsed_request"].get("location") or "that location"
            # Avoid spending a writer call to explain a market this application cannot search.
            truth.summary = (
                "This scout does not support the requested country. No job search was run for "
                f"{location}. India uses Jooble; supported international markets use Adzuna. "
                "Choose a supported country and location."
            )
            notes.append("Out-of-scope market; no jobs source was called.")
        truth.run_notes = report_notes(state, notes)
        truth.metadata = report_metadata(state, config, [])
        brief = truth.model_dump()
        return {
            "brief": brief,
            "brief_json": truth.model_dump_json(),
            "model_calls": [],
            **render({"brief": brief, "market_stats": stats}),
        }
    # The writer receives small supporting ID samples and no raw listing text or full ledger.
    indicators = {
        k: v
        for k, v in stats.items()
        if k not in {"timestamp", "target", "ledger", "evidence_ids", "recent_ids"}
    }
    for group in ("evidence_ids", "recent_ids"):
        indicators[group] = {k: ids[:5] for k, ids in stats[group].items()}
    writer_notes = [note for note in notes if "cache hit" not in note.casefold()]
    writer_run_notes = report_notes(state, writer_notes).model_dump()
    # Cache state and quota counters vary across identical runs but do not affect the brief.
    writer_run_notes.update(cache_hits=0, live_calls=0, calls_remaining={})
    payload = {
        "market_stats": indicators,
        "signals": pack | {"suggested": outlook.model_dump()},
        "run_notes": writer_run_notes,
    }
    receipts = []
    try:
        draft, receipt = structured(
            model,
            MarketBrief,
            WRITE_BRIEF,
            payload,
        )
        failures = receipt.pop("provider_failures", [])
        append_writer_failures(failures, receipts, notes)
        receipts.append(receipt)
        truth.summary = draft.summary
        truth.outlook.reason = draft.outlook.reason
        truth.recommendations.job_title = draft.recommendations.job_title
        for authoritative, prose in zip(truth.insights, draft.insights, strict=True):
            authoritative.text = prose.text
    except Exception as exc:
        failures = getattr(exc, "failures", [])
        append_writer_failures(failures, receipts, notes)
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


def append_writer_failures(failures: list[dict], receipts: list[dict], notes: list[str]) -> None:
    """Keep the same sanitized provider failure in structured and human-readable run records."""
    for failure in failures:
        receipts.append(failure)
        notes.append(
            "write_brief provider "
            f"{failure['provider']}/{failure['model']} failed: "
            f"{failure['error_message']} ({failure['error_class']})."
        )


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
        if r.get("failed"):
            continue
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
            "outlook_min_relevant": cfg.OUTLOOK_MIN_RELEVANT,
            "outlook_high_volume": cfg.OUTLOOK_HIGH_VOLUME,
            "outlook_hard_signals": cfg.OUTLOOK_HARD_TO_FILL_SIGNALS,
            "min_skill_postings": cfg.MIN_SKILL_POSTINGS,
            "min_skill_share": cfg.MIN_SKILL_SHARE,
        },
    )
