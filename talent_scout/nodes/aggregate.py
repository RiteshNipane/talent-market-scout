"""Join parallel extractions and compute all report statistics in Python."""

from datetime import datetime, timezone

from ..config import COUNTRY_CURRENCY, analysis_cap, max_tokens_per_run
from ..evidence import build_ledger
from ..schemas import MarketStats
from ..state import ScoutState
from ..stats.demand import demand, percent
from ..stats.pay import conversion, pay_band
from ..stats.skills import skill_counts
from ..model_usage import cache_hits_by_node, token_total


def joined_analyses(state: ScoutState) -> dict[str, dict]:
    """Join only dispatched IDs, accepting both current batches and older flat checkpoints."""
    allowed = {r["id"] for r in state["relevant"][: analysis_cap()]}
    result = {}
    for batch in state["batch_analyses"]:
        for row in batch.get("results", [batch]):
            if row["id"] in allowed:
                result.setdefault(row["id"], row)
    return result


def evidence_groups(state: ScoutState, analysed: dict, ledger: list[dict]) -> dict[str, list[str]]:
    """Keep missing extractions separate from the undispatched tail of a capped run."""
    ids = [row["id"] for row in state["relevant"]]
    cap = analysis_cap()
    return {
        "fetched": [i for page in state.get("fetch_log", []) for i in page.get("posting_ids", [])],
        "unique": list(
            dict.fromkeys(
                i for page in state.get("fetch_log", []) for i in page.get("unique_ids", [])
            )
        ),
        "analysed": list(analysed),
        "relevant": [r["id"] for r in ledger],
        "unanalysed": [i for i in ids[:cap] if i not in analysed],
        "capped": ids[cap:],
        "disclosed": [r["id"] for r in ledger if r["reported_pay"]],
        "pay_used": [
            r["id"] for r in ledger if r["annual_pay"] is not None and r["pay_status"] != "outlier"
        ],
    }


def aggregate(state: ScoutState) -> dict:
    """Calculate on relevant rows only, retaining all extraction and source denominators."""
    now = datetime.now(timezone.utc)
    plan, request = state["search_plan"], state["parsed_request"]
    native = COUNTRY_CURRENCY.get(plan["country"], "")
    notes = ["Skill and recency shares use all relevant postings. Descriptions are snippets."]
    currency, factor = conversion(native, (request.get("currency") or native).upper(), notes)
    analysed = joined_analyses(state)
    ledger = build_ledger(state, analysed, native, factor, now)
    band, used = pay_band(ledger, currency)
    groups = evidence_groups(state, analysed, ledger)
    skills, breadth = skill_counts(ledger)
    n = len(ledger)
    pages = state.get("fetch_log", [])
    token_cap = max_tokens_per_run()
    token_count = token_total(state.get("model_calls", []))
    token_budget_hit = bool(token_cap and token_count >= token_cap)
    disclosed = len(groups["disclosed"])
    demand_stats = demand(ledger)
    top_three = {name for name, _ in demand_stats["employers"][:3]}
    groups["top_three"] = [r["id"] for r in ledger if r["company"] in top_three]
    stats = MarketStats(
        **demand_stats,
        role=request.get("role") or "Role unspecified",
        location=request.get("location") or "unspecified location",
        timestamp=now.isoformat(),
        allowed_titles=plan.get("title_variants", []),
        target=plan["target_postings"],
        thin=not n
        or n < plan["min_relevant"]
        or any(p["error"] for p in pages)
        or token_budget_hit,
        fetched=sum(p["raw"] for p in pages),
        unique=state.get("unique_count", len(state["relevant"])),
        title_matches=len(state["relevant"]),
        analysed=len(analysed),
        relevant=n,
        unanalysed=len(groups["unanalysed"]),
        capped=len(groups["capped"]),
        n_disclosed=disclosed,
        disclosure_pct=percent(disclosed, n),
        disclosure_rate=disclosed / n if n else None,
        salary_band=band,
        pay_used=used,
        unparseable=sum(r["pay_status"] in {"unparseable", "currency mismatch"} for r in ledger),
        outliers=sum(r["pay_status"] == "outlier" for r in ledger),
        skills=skills,
        skill_breadth=breadth,
        ledger=ledger,
        evidence_ids=groups,
    )
    if stats.thin:
        notes.append(f"Thin data: {n} relevant postings; search minimum {plan['min_relevant']}.")
    if stats.capped or stats.unanalysed:
        notes.append(
            f"{stats.capped} title matches exceeded the cap; {stats.unanalysed} dispatched postings lacked a valid analysis."
        )
    if len(state["relevant"]) >= analysis_cap():
        notes.append(f"Analysis cap reached: {analysis_cap()} postings were dispatched.")
    if token_budget_hit:
        notes.append(
            f"Token budget reached ({token_count}/{token_cap}); stopped additional analysis and marked data thin."
        )
    cache_hits = cache_hits_by_node(state.get("model_calls", []))
    notes.append(
        "Cache hits by node: "
        + ", ".join(f"{node}={count}" for node, count in cache_hits.items())
        + "."
    )
    return {"market_stats": stats.model_dump(), "thin_data": stats.thin, "run_notes": notes}
