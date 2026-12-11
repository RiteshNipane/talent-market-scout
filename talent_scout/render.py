def render(state):
    brief, stats = state["brief"], state["market_stats"]
    rec = brief["recommendations"]
    notes = brief["run_notes"]
    lines = [f"# Hiring brief | {rec['job_title']}", "", brief["summary"], "", "## Insights", ""]
    for insight in brief["insights"]:
        ids = ", ".join(insight["evidence_posting_ids"]) or "none"
        lines.append(
            f"- {insight['text']} **{insight['confidence']} confidence** "
            f"({insight['confidence_rationale']}) Evidence IDs: {ids}."
        )
    lines += [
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
    lines += [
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
    lines += ["- " + x for x in notes["assumptions"] + notes["errors"]]
    lines += ["", "Source: [Adzuna job advertisements](https://www.adzuna.com/)."]
    return {"brief_markdown": "\n".join(lines) + "\n"}


def display(value, suffix=""):
    return "unavailable" if value is None else f"{value}{suffix}"
