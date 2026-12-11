import re
from rapidfuzz.fuzz import ratio


def words(text):
    return re.findall(r"[\w+#]+", text.casefold())


def normalize_dedupe(state):
    groups = {}
    unique = []
    variants = [set(words(v)) for v in state["search_plan"]["title_variants"]]
    for row in state["postings"]:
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
    raw = sum(item["raw"] for item in state["fetch_log"])
    return {
        "relevant": relevant,
        "unique_count": len(unique),
        "run_notes": [
            f"Fetched {raw} records across pages; {len(unique)} unique; {len(relevant)} title matches."
        ],
    }
