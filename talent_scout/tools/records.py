"""Convert the source's listing records to compact evidence rows."""

import hashlib
import html
import json
import re
from ..schemas import Posting


def clean(text: object) -> str:
    """Remove markup from snippets before using them as extraction input."""
    return html.unescape(re.sub("<[^>]+>", "", str(text or ""))).strip()


def parse_posting(row: dict) -> Posting:
    """Keep predicted salaries distinguishable from employer disclosures."""
    title = clean(row.get("title"))
    company = clean((row.get("company") or {}).get("display_name"))
    location = clean((row.get("location") or {}).get("display_name"))
    if not title:
        raise ValueError("missing title")
    # Some feeds omit an ID. A stable local key keeps the row traceable on replay.
    identity = json.dumps([title, company, location, row.get("description")], ensure_ascii=False)
    key = str(row.get("id") or "local-" + hashlib.sha256(identity.encode()).hexdigest()[:20])
    disclosed = str(row.get("salary_is_predicted")).lower() in {"0", "false"}
    has_pay = row.get("salary_min") is not None or row.get("salary_max") is not None
    return Posting(
        id=f"adzuna:{key}",
        source="adzuna",
        salary_source="listed" if disclosed and has_pay else "none",
        title=title,
        company=company,
        location=location,
        created=str(row.get("created") or ""),
        description=clean(row.get("description")),
        salary_min=row.get("salary_min"),
        salary_max=row.get("salary_max"),
        disclosed=disclosed,
    )


def parse_row(row: dict) -> dict:
    """Expose the JSON representation used by older cache analysis scripts."""
    return parse_posting(row).model_dump()
