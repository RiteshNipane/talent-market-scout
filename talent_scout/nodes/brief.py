import re
from langchain_core.runnables import RunnableConfig

from ..render import render
from .. import config as cfg
from ..llm import structured
from ..schemas import HiringOutlook, Insight, MarketBrief, Metadata, Recommendations, RunNotes


def confidence(n, coverage, thin):
    if n < cfg.MEDIUM_N:
        return "Low"
    if n >= cfg.HIGH_N and coverage >= cfg.HIGH_COVERAGE and not thin:
        return "High"
    if n < cfg.HIGH_N or coverage >= cfg.MEDIUM_COVERAGE:
        return "Medium"
    return "Low"


def evidence(text, rows, total, thin):
    n = len(rows)
    coverage = n / total if total else 0
    return Insight(
        text=text,
        n_postings=n,
        confidence=confidence(n, coverage, thin),
        confidence_rationale=f"{n} supporting records among {total} analysed; "
        + ("thin sample." if thin else "standard thresholds."),
        evidence_posting_ids=[r["id"] for r in rows[:5]],
    )


def baseline(state):
    stats = state["market_stats"]
    n, rows = stats["analysed"], stats["ledger"]
    pay_rows = [r for r in rows if r["annual_pay"] is not None and r["pay_status"] != "outlier"]
    skills = stats["skills"]
    top = skills[0]["name"] if skills else None
    skill_rows = [r for r in rows if top and top in r["skills"]]
    insights = [
        evidence(
            f"The search found {n} relevant postings in the analysed sample.",
            rows,
            n,
            stats["thin"],
        ),
        evidence(
            f"{len(pay_rows)} postings supplied comparable annual pay.", pay_rows, n, stats["thin"]
        ),
        evidence(
            (
                f"{len(skill_rows)} postings mentioned {top}."
                if top
                else "No skills were identified in the snippets."
            ),
            skill_rows,
            n,
            stats["thin"],
        ),
    ]
    strong = (
        n >= stats["target"]
        and (stats["disclosure_pct"] or 0) >= 30
        and (stats["recent_pct"]["7"] or 0) >= 50
        and (stats["top_employer_pct"] or 0) < 50
        and len(skills) >= 3
    )
    label = "Hard to fill" if strong else "Competitive"
    if (
        n >= cfg.HIGH_N
        and not stats["thin"]
        and (stats["recent_pct"]["7"] or 0) < 25
        and stats["dated"] == n
    ):
        label = "Favourable"
    reason = f"Demand-side proxy: {n} relevant postings; limited evidence for a firmer assessment."
    if not stats["thin"]:
        reason = (
            f"Demand-side proxy: {stats['recent_pct']['7']}% of the sample was posted within 7 days, "
            f"against a search target of {stats['target']} postings."
        )
    scope = state["parsed_request"]
    summary = f"The search identified {n} relevant postings. " + (
        "The small sample limits this hiring assessment."
        if stats["thin"]
        else "The sample describes advertised employer demand."
    )
    return MarketBrief(
        summary=summary,
        insights=insights,
        outlook=HiringOutlook(label=label, reason=reason),
        recommendations=Recommendations(
            job_title=scope["role"] or "Role unspecified",
            salary_band=stats["salary_band"],
            lead_skills=[s["name"] for s in skills[:5]],
        ),
    )


def numbers(text):
    return sorted(re.findall(r"(?<!\w)\d+(?:[.,]\d+)*(?:%)?", text))


def write_brief(state, config: RunnableConfig, model, fallback=None, model_names=None):
    stats = state["market_stats"]
    truth = baseline(state)
    payload = {
        "computed_brief": truth.model_dump(exclude_none=True),
        "indicators": {k: v for k, v in stats.items() if k != "ledger"},
        "allowed_titles": [
            truth.recommendations.job_title,
            *state["search_plan"]["title_variants"],
        ],
    }
    receipts = []
    issue = ""
    for candidate_model in (model, fallback or model):
        try:
            draft, receipt = structured(
                candidate_model,
                MarketBrief,
                "Write an evidence-backed market brief using only these computed facts. Rephrase the "
                "summary (2-3 sentences), then volume, comparable pay and top skill insights in that "
                "order. Preserve the exact numbers, units and meanings in each respective field. "
                "Keep the suggested outlook label and its demand-side caveat. Choose a title from "
                "allowed_titles. Never infer candidate supply. Leave metadata and run_notes null. "
                + issue,
                payload,
            )
            receipts.append(receipt)
            fields = [(draft.summary, truth.summary), (draft.outlook.reason, truth.outlook.reason)]
            fields += [
                (d.text, t.text) for d, t in zip(draft.insights, truth.insights, strict=True)
            ]
            if any(numbers(d) != numbers(t) for d, t in fields):
                raise ValueError("A numeric claim changed in its field")
            if not 2 <= len(re.split(r"(?<=[.!?])\s+", draft.summary.strip())) <= 3:
                raise ValueError("Summary requires two or three sentences")
            if (
                draft.recommendations.job_title not in payload["allowed_titles"]
                or draft.outlook.label != truth.outlook.label
            ):
                raise ValueError("Unsupported title or outlook")
            if (
                "demand-side" not in draft.outlook.reason.casefold()
                or "\n" in draft.outlook.reason.strip()
            ):
                raise ValueError("Outlook requires a one-line demand-side caveat")
            truth.summary = draft.summary
            truth.outlook.reason = draft.outlook.reason
            truth.recommendations.job_title = draft.recommendations.job_title
            for authoritative, prose in zip(truth.insights, draft.insights):
                authoritative.text = prose.text
            break
        except Exception as exc:
            # Validation details from a provider can contain snippets or a request URL.
            reason = str(exc) if type(exc) is ValueError else type(exc).__name__
            issue = f"Previous draft failed validation ({reason[:140]}). Correct the draft."
    else:
        issue += " Used the deterministic brief."
    notes = list(state["run_notes"])
    if issue:
        notes.append(issue)
    truth.run_notes = RunNotes(
        questions_asked=[p["question"] for p in state["qa_pairs"]],
        answers_given=[p["answer"] for p in state["qa_pairs"]],
        postings_fetched=sum(p["raw"] for p in state["fetch_log"]),
        postings_unique=state["unique_count"],
        postings_analysed=stats["analysed"],
        retries_used=state.get("retry_count", 0),
        assumptions=notes,
        cache_hits=sum(p["cache_hit"] for p in state["fetch_log"]),
        errors=state["errors"],
    )
    truth.metadata = Metadata(
        run_id=config["configurable"]["thread_id"],
        timestamp=stats["timestamp"],
        models={r["node"]: f"{r['provider']}/{r['model']}" for r in state["model_calls"] + receipts},
        thresholds={
            "high_n": cfg.HIGH_N,
            "medium_n": cfg.MEDIUM_N,
            "high_coverage": cfg.HIGH_COVERAGE,
            "medium_coverage": cfg.MEDIUM_COVERAGE,
        },
    )
    brief = truth.model_dump()
    return {"brief": brief, "brief_json": truth.model_dump_json(), "model_calls": receipts,
            **render({"brief": brief, "market_stats": stats})}
