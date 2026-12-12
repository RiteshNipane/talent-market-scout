def render(state: dict) -> dict:
    """Render the verified report without asking a model to restate the numbers."""
    brief, stats = state["brief"], state["market_stats"]
    rec = brief["recommendations"]
    lines = [f"# Hiring brief | {rec['job_title']}", "", brief["summary"], "", "## Insights", ""]
    for insight in brief["insights"]:
        ids = ", ".join(insight["evidence_posting_ids"]) or "none"
        lines.append(
            f"- {insight['text']} **{insight['confidence']} confidence** "
            f"({insight['confidence_rationale']}) Evidence IDs: {ids}."
        )

    lines += demand_lines(stats) + recommendation_lines(rec, stats) + run_lines(brief)
    return {"brief_markdown": "\n".join(lines) + "\n"}


def demand_lines(stats: dict) -> list[str]:
    """Render volume and recency with the observed denominator."""
    return [
        "",
        "## Demand",
        "",
        f"Median posting age in days: {display(stats['median_age'])}.",
        "Share posted in the last 7 / 14 / 30 days: "
        + " / ".join(display(stats["recent_pct"][d], "%") for d in ("7", "14", "30"))
        + ".",
        "Top employers: "
        + (", ".join(f"{k} ({v})" for k, v in stats["employers"]) or "unavailable")
        + ".",
        f"Largest employer share: {display(stats['top_employer_pct'], '%')}.",
        "",
    ]


def recommendation_lines(rec: dict, stats: dict) -> list[str]:
    """Pair the evidence-backed salary band with skill frequencies."""
    lines = [
        "## Recommendations",
        "",
        f"Suggested job title: {rec['job_title']}.",
    ]
    band = rec["salary_band"]
    if band:
        lines.append(
            f"Annual salary: {band['currency']} {band['median']:,.2f} median "
            f"(middle 50%: {band['low']:,.2f} to {band['high']:,.2f})."
        )
    else:
        lines.append("Salary band unavailable from comparable disclosed pay.")
    lines += [
        f"Pay disclosed: {stats['n_disclosed']} postings ({display(stats['disclosure_pct'], '%')}). "
        f"Comparable: {stats['pay_used']}. Unparseable or mismatched: {stats['unparseable']}. "
        f"Outliers excluded: {stats['outliers']}.",
        "Lead the JD with: "
        + (", ".join(rec["lead_skills"]) or "insufficient skill evidence")
        + ".",
        "",
        "### Skills in posting snippets",
        "",
        "| Skill | Postings | Share |",
        "|---|---:|---:|",
    ]
    lines += [f"| {s['name']} | {s['count']} | {s['share_pct']}% |" for s in stats["skills"]]
    return lines


def run_lines(brief: dict) -> list[str]:
    """Show what the search covered and what the hiring outlook can support."""
    notes = brief["run_notes"]
    lines = [
        "",
        "## Hiring outlook",
        "",
        f"**{brief['outlook']['label']}**. {brief['outlook']['reason']}",
        "",
        "## Run notes",
        "",
        f"Fetched {notes['postings_fetched']} records, "
        f"{notes['postings_unique']} unique, {notes['postings_analysed']} analysed. "
        f"Search widenings: {notes['retries_used']}. Cache hits: {notes['cache_hits']}.",
        "",
    ]
    lines += [
        f"- {q} Answer: {a}" for q, a in zip(notes["questions_asked"], notes["answers_given"])
    ]
    if notes.get("sources"):
        sources = ", ".join(dict.fromkeys(notes["sources"]))
        lines.append(f"- Job sources: {sources}. Live search attempts: {notes['live_calls']}.")
    for source, remaining in notes.get("calls_remaining", {}).items():
        lines.append(f"- {source.capitalize()} calls remaining in this workspace: {remaining}.")
    lines += ["- " + x for x in notes["assumptions"] + notes["errors"]]
    lines += ["", "Source: [The Adzuna API](https://www.adzuna.co.uk/)."]
    return lines


def display(value: float | int | None, suffix: str = "") -> str:
    """Distinguish an unknown denominator from a measured zero."""
    return "unavailable" if value is None else f"{value}{suffix}"
