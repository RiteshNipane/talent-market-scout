"""Render the public MarketBrief JSON without access to a model, source, or clock."""


def cell(value: str) -> str:
    """Preserve Markdown table structure when source-derived text contains delimiters."""
    return " ".join(value.splitlines()).replace("|", "\\|")


def render(state: dict) -> dict:
    """Accept a serialized brief, or the graph envelope used by older callers."""
    brief = state.get("brief", state)
    rec, outlook, notes = brief["recommendations"], brief["outlook"], brief["run_notes"]
    lines = [
        f"# Hiring brief | {rec['job_title']}",
        "",
        brief["summary"],
        "",
        "## Insights",
        "",
        "| Observation | Confidence | n | Basis | Example posting IDs |",
        "|---|---|---:|---|---|",
    ]
    for item in brief["insights"]:
        fields = [
            item["text"],
            item["confidence"],
            str(item["n_postings"]),
            item["confidence_rationale"],
            ", ".join(item["evidence_posting_ids"]) or "—",
        ]
        lines.append("| " + " | ".join(cell(field) for field in fields) + " |")
    lines += recommendations(rec) + [
        "",
        "## Hiring outlook",
        "",
        f"**{outlook['label']} ({outlook['confidence']} confidence)**. {outlook['reason']}",
    ]
    if notes:
        lines += run_lines(notes)
    lines += ["", "## Evidence appendix", ""]
    if brief.get("skill_evidence"):
        lines += ["| Skill | Postings | Share | Example posting IDs |", "|---|---:|---:|---|"]
        for skill in brief["skill_evidence"]:
            ids = cell(", ".join(skill["example_posting_ids"]))
            lines.append(
                f"| {cell(skill['name'])} | {skill['count']} | {skill['share_pct']}% | {ids} |"
            )
    else:
        lines.append("No skills with posting-level evidence.")
    if notes and "adzuna" in notes.get("sources_used", []):
        lines.extend(["", "Source: [The Adzuna API](https://www.adzuna.co.uk/)."])
    return {"brief_markdown": "\n".join(lines) + "\n"}


def recommendations(rec: dict) -> list[str]:
    """Render recommendations as a compact evidence table for Markdown and the UI."""
    lines = [
        "",
        "## Recommendations",
        "",
        "| Recommendation | Evidence |",
        "|---|---|",
        f"| Suggested job title | {cell(rec['job_title'])} |",
    ]
    band = rec["salary_band"]
    if band:
        salary = (
            f"{band['currency']} {band['median']:,.2f} median "
            f"(middle 50%: {band['low']:,.2f} to {band['high']:,.2f})"
        )
    else:
        salary = "Unavailable from comparable disclosed pay"
    disclosed = rec.get("salary_n_disclosed", 0)
    salary += (
        f"; {disclosed} disclosed {'salary' if disclosed == 1 else 'salaries'}; "
        f"{rec.get('salary_confidence', 'Low')} confidence"
    )
    lines.append(f"| Annual salary | {cell(salary)} |")
    if rec["lead_skills"]:
        skills = ", ".join(rec["lead_skills"])
        postings = rec.get("lead_skill_basis_postings", 0)
        basis = f"{skills}; based on {postings} {'posting' if postings == 1 else 'postings'}"
    else:
        basis = "not enough evidence for lead skills"
    lines.append(f"| Lead skills | {cell(basis)} |")
    return lines


def run_lines(notes: dict) -> list[str]:
    """Show the separate search and extraction denominators and source activity."""
    lines = [
        "",
        "## Run notes",
        "",
        f"Fetched {notes['postings_fetched']} records, {notes['postings_unique']} unique, "
        f"{notes['postings_analysed']} analysed, {notes['postings_relevant']} relevant.",
        f"Unanalysed after dispatch: {notes['postings_unanalysed']}. Outside analysis cap: {notes['postings_capped']}.",
        f"Search widenings: {notes['retries_used']}. Cache hits: {notes['cache_hits']}. Live search attempts: {notes['live_calls']}.",
        "",
    ]
    for q, a in zip(notes["questions_asked"], notes["answers_given"]):
        lines.append(f"- {q} Answer: {a}")
    for src, left in notes["calls_remaining"].items():
        lines.append(f"- {src.capitalize()} calls remaining in this workspace: {left}.")
    lines += ["- " + note for note in notes["assumptions"] + notes["errors"]]
    return lines
