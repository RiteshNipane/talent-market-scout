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
        f"**{outlook['label']}**. {outlook['reason']}",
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
    """Show unavailable pay explicitly instead of rendering a zero band."""
    lines = ["", "## Recommendations", "", f"Suggested job title: {rec['job_title']}."]
    band = rec["salary_band"]
    if band:
        lines.append(
            f"Annual salary: {band['currency']} {band['median']:,.2f} median (middle 50%: {band['low']:,.2f} to {band['high']:,.2f})."
        )
    else:
        lines.append("Salary band unavailable from comparable disclosed pay.")
    lines.append("Lead skills: " + (", ".join(rec["lead_skills"]) or "insufficient evidence") + ".")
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
