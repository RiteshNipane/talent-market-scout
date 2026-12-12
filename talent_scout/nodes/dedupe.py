import re
from langchain_core.messages import ToolMessage
from ..state import merge_postings, ScoutState
from rapidfuzz.fuzz import ratio


def words(text: str) -> list[str]:
    """Tokenize technical terms while retaining C++ and C#."""
    return re.findall(r"[\w+#]+", text.casefold())


def normalize_dedupe(state: ScoutState) -> dict:
    """Collect this round's artifacts once, then filter the accumulated postings."""
    messages = [m for m in state.get("messages", []) if isinstance(m, ToolMessage)]
    artifacts = [m.artifact for m in messages if m.artifact]
    pages = [a["log"] for a in artifacts]
    errors = [p["error"] for p in pages if p["error"]]
    errors.extend("Invalid search arguments." for m in messages if not m.artifact)
    incoming = [row for a in artifacts for row in a["rows"]]
    postings = merge_postings(state["postings"], incoming)
    groups = {}
    unique = []
    variants = [set(words(v)) for v in state["search_plan"]["title_variants"]]
    for row in postings:
        title = " ".join(words(row["title"]))
        company = " ".join(words(row["company"]))
        location = " ".join(words(row["location"]))
        group = groups.setdefault((company, location), [])
        snippet = " ".join(words(row["description"][:160]))
        # Require a known employer/location to avoid merging unrelated anonymous ads.
        if (
            company
            and location
            and any(
                title == t or (snippet and s and ratio(title, t) >= 93 and ratio(snippet, s) >= 95)
                for t, s in group
            )
        ):
            continue
        group.append((title, snippet))
        unique.append(row)
    relevant = [row for row in unique if any(v and v <= set(words(row["title"])) for v in variants)]
    raw = sum(item["raw"] for item in state["fetch_log"] + pages)
    return {
        "postings": incoming, "fetch_log": pages, "errors": errors,
        "thin_data": len(relevant) < state["search_plan"].get("min_relevant", 1) or bool(errors),
        "relevant": relevant,
        "unique_count": len(unique),
        "run_notes": [
            f"Fetched {raw} records across pages; {len(unique)} unique; {len(relevant)} title matches."
        ],
    }
