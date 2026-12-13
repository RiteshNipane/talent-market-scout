"""Independently recompute sample metrics from a saved brief's evidence ledger."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

from rapidfuzz.fuzz import ratio

ANNUAL_FLOOR = {"INR": 150_000, "default": 15_000}
ANNUAL_CEILING = {"INR": 100_000_000, "default": 10_000_000}
PERIOD_CEILING = {
    "hourly": {"INR": 10_000, "default": 1_000},
    "daily": {"INR": 80_000, "default": 8_000},
    "monthly": {"INR": 2_000_000, "default": 100_000},
    "annual": ANNUAL_CEILING,
}
PERIOD_FACTOR = {"annual": 1, "monthly": 12, "daily": 260, "hourly": 2080}
PERIOD_NAMES = {
    "year": "annual",
    "month": "monthly",
    "day": "daily",
    "hour": "hourly",
    "unknown": "unknown",
}
IQR_FENCE = 1.5
MEDIUM_COVERAGE = 0.30
TOP_SKILLS = 15
TITLE_SIMILARITY = 93
SNIPPET_SIMILARITY = 95


def percentile(values: list[float], fraction: float) -> float:
    """Linearly interpolate between sorted observations, matching the report definition."""
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    low, high = math.floor(index), math.ceil(index)
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def _words(value: str) -> list[str]:
    """Tokenize titles and snippets with the same punctuation-preserving rules."""
    return re.findall(r"[\w+#]+", value.casefold())


def _dedupe_postings(postings: list[dict]) -> list[dict]:
    """Recompute ID and fuzzy deduplication from the saved source posting snapshots."""
    by_id = {}
    for row in postings:
        by_id.setdefault(row["id"], row)

    groups: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    unique = []
    for row in by_id.values():
        title = " ".join(_words(row.get("title", "")))
        company = " ".join(_words(row.get("company", "")))
        location = " ".join(_words(row.get("location", "")))
        snippet = " ".join(_words(row.get("description", "")[:160]))
        group = groups[(company, location)]
        duplicate = bool(company and location) and any(
            title == old_title
            or (
                snippet
                and old_snippet
                and ratio(title, old_title) >= TITLE_SIMILARITY
                and ratio(snippet, old_snippet) >= SNIPPET_SIMILARITY
            )
            for old_title, old_snippet in group
        )
        if duplicate:
            continue
        group.append((title, snippet))
        unique.append(row)
    return unique


def _title_matches(postings: list[dict], allowed_titles: list[str]) -> list[dict]:
    """Apply the deterministic planned-title token filter to the deduplicated postings."""
    variants = [set(_words(title)) for title in allowed_titles]
    return [
        row
        for row in postings
        if any(variant and variant <= set(_words(row.get("title", ""))) for variant in variants)
    ]


def annualize(row: dict, report_currency: str) -> tuple[float | None, str]:
    """Recompute whether listed bounds are comparable, without importing app code."""
    if not row.get("reported_pay"):
        return None, "undisclosed"

    low, high = row.get("salary_min"), row.get("salary_max")
    values = [value for value in (low, high) if value is not None]
    if not values or any(value <= 0 or not math.isfinite(value) for value in values):
        return None, "unparseable"
    if len(values) == 2 and low > high:
        return None, "unparseable"

    source_currency = str(row.get("source_currency") or "").upper()
    hint = str(row.get("currency_hint") or source_currency).upper()
    if hint not in {"", "UNKNOWN", source_currency} or source_currency != report_currency:
        return None, "currency mismatch"

    midpoint = sum(values) / len(values)
    period = PERIOD_NAMES.get(str(row.get("period_hint") or "unknown"), row.get("period_hint"))
    if period == "unknown":
        floor = ANNUAL_FLOOR.get(report_currency, ANNUAL_FLOOR["default"])
        if midpoint < floor:
            return None, "unparseable"
        period = "annual"
    if period not in PERIOD_CEILING:
        return None, "unparseable"

    ceiling = PERIOD_CEILING[period].get(report_currency, PERIOD_CEILING[period]["default"])
    if max(values) > ceiling:
        return None, "unparseable"
    annual = midpoint * PERIOD_FACTOR[period]
    annual_ceiling = ANNUAL_CEILING.get(report_currency, ANNUAL_CEILING["default"])
    if annual > annual_ceiling:
        return None, "unparseable"
    return round(annual, 2), period


def _emit_ids(label: str, ids: list[str]) -> None:
    """Print every supporting ID in short lines so a reviewer can check the evidence."""
    print(f"  {label} ({len(ids)}):")
    if not ids:
        print("    (none)")
        return
    for start in range(0, len(ids), 4):
        print("    " + ", ".join(ids[start : start + 4]))


def _same(actual: object, expected: object) -> bool:
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(float(actual), float(expected), rel_tol=1e-9, abs_tol=0.01)
    return actual == expected


def _check(label: str, actual: object, expected: object, ids: list[str]) -> bool:
    passed = _same(actual, expected)
    if isinstance(actual, list) and isinstance(expected, list):
        details = f"saved and recomputed {len(actual)} IDs"
    else:
        details = f"saved={expected!r}, recomputed={actual!r}"
    print(f"{'PASS' if passed else 'FAIL'} {label}: {details}")
    _emit_ids("supporting posting IDs", ids)
    return passed


def _check_counts(stats: dict, ledger: list[dict], brief: dict) -> tuple[bool, list[dict]]:
    """Recompute source and ledger counts from the archived postings and page audit."""
    evidence = stats["evidence_ids"]
    analysed = evidence.get("analysed", [])
    unanalysed = evidence.get("unanalysed", [])
    capped = evidence.get("capped", [])
    analysis_ids = analysed + unanalysed + capped
    source_postings = brief.get("source_postings", [])
    fetch_pages = brief.get("fetch_pages", [])
    fetched_ids = [posting_id for page in fetch_pages for posting_id in page.get("posting_ids", [])]
    fetched_count = sum(page.get("raw", 0) for page in fetch_pages)
    unique_postings = _dedupe_postings(source_postings)
    unique_ids = [row["id"] for row in unique_postings]
    title_rows = _title_matches(unique_postings, stats.get("allowed_titles", []))
    title_ids = [row["id"] for row in title_rows]
    relevant_ids = [row["id"] for row in ledger]
    disclosed_ids = [row["id"] for row in ledger if row.get("reported_pay")]
    dated_ids = [row["id"] for row in ledger if row.get("age_days") is not None]
    employer_rows = defaultdict(list)
    for row in ledger:
        if row.get("company"):
            employer_rows[row["company"]].append(row["id"])

    pay_rows: list[dict] = []
    pay_statuses: dict[str, str] = {}
    for row in ledger:
        amount, status = annualize(row, str(row.get("source_currency") or "").upper())
        pay_statuses[row["id"]] = status
        if amount is not None:
            pay_rows.append({"id": row["id"], "annual_pay": amount})

    candidate_values = [row["annual_pay"] for row in pay_rows]
    outlier_ids: list[str] = []
    if len(candidate_values) >= 4:
        q1, q3 = percentile(candidate_values, 0.25), percentile(candidate_values, 0.75)
        width = q3 - q1
        if width > 0:
            lower, upper = q1 - IQR_FENCE * width, q3 + IQR_FENCE * width
            outlier_ids = [row["id"] for row in pay_rows if not lower <= row["annual_pay"] <= upper]
    outlier_set = set(outlier_ids)
    saved_pay_checks = []
    for row in ledger:
        amount, status = annualize(row, str(row.get("source_currency") or "").upper())
        expected_status = "outlier" if row["id"] in outlier_set else status
        status_ok = expected_status == row.get("pay_status")
        amount_ok = _same(amount, row.get("annual_pay"))
        saved_pay_checks.append(status_ok and amount_ok)
        if not status_ok:
            print(
                f"FAIL pay classification {row['id']}: "
                f"saved={row.get('pay_status')!r}, recomputed={expected_status!r}"
            )
        if not amount_ok:
            print(
                f"FAIL annual pay {row['id']}: "
                f"saved={row.get('annual_pay')!r}, recomputed={amount!r}"
            )
    used_rows = [row for row in pay_rows if row["id"] not in outlier_set]
    unparseable_ids = [
        row["id"]
        for row in ledger
        if pay_statuses[row["id"]] in {"unparseable", "currency mismatch"}
    ]

    skills_to_ids: dict[str, list[str]] = defaultdict(list)
    for row in ledger:
        for skill in sorted(set(row.get("skills") or [])):
            skills_to_ids[skill].append(row["id"])
    breadth_ids = {
        skill: ids
        for skill, ids in skills_to_ids.items()
        if ledger and len(ids) / len(ledger) >= MEDIUM_COVERAGE
    }
    breadth = len(breadth_ids)
    known_ids = [row["id"] for row in ledger if row.get("company")]

    checks = [
        _check(
            "fetched",
            fetched_count,
            stats.get("fetched"),
            fetched_ids,
        ),
        _check("fetched page IDs", fetched_ids, evidence.get("fetched", []), fetched_ids),
        _check(
            "fetched raw rows match IDs",
            all(page.get("raw", 0) == len(page.get("posting_ids", [])) for page in fetch_pages),
            True,
            fetched_ids,
        ),
        _check(
            "source posting ID order",
            [row["id"] for row in source_postings],
            list(dict.fromkeys(fetched_ids)),
            [row["id"] for row in source_postings],
        ),
        _check(
            "unique",
            len(unique_ids),
            stats.get("unique"),
            unique_ids,
        ),
        _check("unique evidence IDs", unique_ids, evidence.get("unique", []), unique_ids),
        _check("title_matches", len(title_ids), stats.get("title_matches"), title_ids),
        _check("analysed", len(analysed), stats.get("analysed"), analysed),
        _check(
            "analysis ID partition",
            sorted(analysis_ids),
            sorted(title_ids),
            title_ids,
        ),
        _check("relevant", len(relevant_ids), stats.get("relevant"), relevant_ids),
        _check("unanalysed", len(unanalysed), stats.get("unanalysed"), unanalysed),
        _check("capped", len(capped), stats.get("capped"), capped),
        _check("dated", len(dated_ids), stats.get("dated"), dated_ids),
        _check("known_employers_n", len(known_ids), stats.get("known_employers_n"), known_ids),
        _check(
            "employer_count",
            len(employer_rows),
            stats.get("employer_count"),
            [posting_id for ids in employer_rows.values() for posting_id in ids],
        ),
        _check("n_disclosed", len(disclosed_ids), stats.get("n_disclosed"), disclosed_ids),
        _check(
            "pay_used",
            len(used_rows),
            stats.get("pay_used"),
            [row["id"] for row in used_rows],
        ),
        _check("unparseable", len(unparseable_ids), stats.get("unparseable"), unparseable_ids),
        _check("outliers", len(outlier_ids), stats.get("outliers"), outlier_ids),
        _check(
            "skill_breadth",
            breadth,
            stats.get("skill_breadth"),
            [i for ids in breadth_ids.values() for i in ids],
        ),
        _check("relevant evidence IDs", relevant_ids, evidence.get("relevant", []), relevant_ids),
        _check(
            "disclosed evidence IDs", disclosed_ids, evidence.get("disclosed", []), disclosed_ids
        ),
        _check(
            "pay-used evidence IDs",
            [r["id"] for r in used_rows],
            evidence.get("pay_used", []),
            [r["id"] for r in used_rows],
        ),
    ]
    for company, ids in sorted(employer_rows.items()):
        print(f"  employer {company!r}: {', '.join(ids)}")
    for skill in sorted(breadth_ids):
        _emit_ids(f"broad skill {skill}", breadth_ids[skill])
    return all(checks) and all(saved_pay_checks), used_rows


def _check_pay(stats: dict, ledger: list[dict], used_rows: list[dict]) -> bool:
    """Recompute annual salary quartiles and verify each contributing posting."""
    currency = str((stats.get("salary_band") or {}).get("currency") or "").upper()
    if not currency:
        currency = str(next((r.get("source_currency") for r in ledger), "")).upper()
    support_ids = [row["id"] for row in used_rows]
    amounts = {row["id"]: row["annual_pay"] for row in used_rows}
    valid_values = [amounts[posting_id] for posting_id in support_ids]
    expected_band = stats.get("salary_band")
    actual_band = None
    if valid_values:
        actual_band = {
            "low": round(percentile(valid_values, 0.25), 2),
            "median": round(percentile(valid_values, 0.5), 2),
            "high": round(percentile(valid_values, 0.75), 2),
            "currency": currency,
            "period": "annual",
        }
    band_ok = _check("annual pay band", actual_band, expected_band, support_ids)
    for posting_id in support_ids:
        row = next((item for item in ledger if item["id"] == posting_id), {})
        print(
            f"  pay evidence {posting_id}: bounds={row.get('salary_min')}..{row.get('salary_max')} "
            f"{row.get('period_hint')} {row.get('source_currency')}; annual={amounts.get(posting_id)}"
        )
    for key, fraction in (("p25", 0.25), ("median", 0.5), ("p75", 0.75)):
        saved_key = "low" if key == "p25" else "high" if key == "p75" else "median"
        saved = expected_band.get(saved_key) if expected_band else None
        actual = round(percentile(valid_values, fraction), 2) if valid_values else None
        band_ok = _check(key, actual, saved, support_ids) and band_ok
    return band_ok


def _check_disclosure(stats: dict, ledger: list[dict]) -> bool:
    """Check both the disclosed numerator and the relevant-posting denominator."""
    denominator_ids = [row["id"] for row in ledger]
    disclosed_ids = [row["id"] for row in ledger if row.get("reported_pay")]
    actual = len(disclosed_ids) / len(ledger) if ledger else None
    saved = stats.get("disclosure_rate")
    passed = _check("disclosure_rate", actual, saved, disclosed_ids)
    percent_ok = _check(
        "disclosure_pct",
        round(100 * len(disclosed_ids) / len(ledger), 1) if ledger else None,
        stats.get("disclosure_pct"),
        disclosed_ids,
    )
    print(f"  denominator: {len(ledger)} relevant postings")
    _emit_ids("denominator posting IDs", denominator_ids)
    return passed and percent_ok


def _check_skills(stats: dict, ledger: list[dict]) -> bool:
    """Recompute all skill counts from distinct skills per posting and verify the appendix."""
    support: dict[str, list[str]] = defaultdict(list)
    for row in ledger:
        for skill in sorted(set(row.get("skills") or [])):
            support[skill].append(row["id"])
    names = sorted(support, key=lambda skill: (-len(support[skill]), skill))[:TOP_SKILLS]
    saved_skills = stats.get("skills", [])
    passed = len(names) == len(saved_skills)
    for index, skill in enumerate(names):
        ids = support[skill]
        actual = {
            "name": skill,
            "count": len(ids),
            "share_pct": round(100 * len(ids) / len(ledger), 1) if ledger else 0,
        }
        saved = saved_skills[index] if index < len(saved_skills) else {}
        fields_match = all(actual[key] == saved.get(key) for key in actual)
        fields_match = fields_match and saved.get("example_posting_ids") == ids[:3]
        passed = fields_match and passed
        print(
            f"{'PASS' if fields_match else 'FAIL'} top skill {index + 1}: "
            f"{actual['name']}={actual['count']} ({actual['share_pct']}%), "
            f"saved={saved.get('name')}:{saved.get('count')}"
        )
        _emit_ids("supporting posting IDs", ids)
    if len(names) != len(saved_skills):
        print(f"FAIL skill list length: saved={len(saved_skills)}, recomputed={len(names)}")
    return passed


def _check_replicated_logs(stats: dict) -> bool:
    """Catch disagreement between the separately stored recent-age summaries and ledger."""
    ledger = stats.get("ledger", [])
    checks = []
    ages = [row["age_days"] for row in ledger if row.get("age_days") is not None]
    checks.append(
        _check(
            "median_age",
            median(ages) if ages else None,
            stats.get("median_age"),
            [r["id"] for r in ledger if r.get("age_days") is not None],
        )
    )
    for days in (7, 14, 30):
        ids = [
            row["id"]
            for row in ledger
            if row.get("age_days") is not None and row["age_days"] <= days
        ]
        saved_ids = stats.get("recent_ids", {}).get(str(days), [])
        checks.append(_check(f"recent_ids[{days}]", ids, saved_ids, ids))
        expected_pct = round(100 * len(ids) / len(ledger), 1) if ledger else None
        checks.append(
            _check(
                f"recent_pct[{days}]", expected_pct, stats.get("recent_pct", {}).get(str(days)), ids
            )
        )
    return all(checks)


def trace(path: Path) -> bool:
    """Print evidence IDs for key metrics and return whether all saved values match."""
    brief = json.loads(path.read_text(encoding="utf-8"))
    stats = brief["market_stats"]
    ledger = stats["ledger"]
    print(f"\n=== {path} ===")
    counts_ok, used_rows = _check_counts(stats, ledger, brief)
    pay_ok = _check_pay(stats, ledger, used_rows)
    disclosure_ok = _check_disclosure(stats, ledger)
    skills_ok = _check_skills(stats, ledger)
    logs_ok = _check_replicated_logs(stats)
    passed = counts_ok and pay_ok and disclosure_ok and skills_ok and logs_ok
    print(f"{'PASS' if passed else 'FAIL'} overall trace")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief", type=Path, nargs="+", help="One or more saved brief.json files")
    args = parser.parse_args()
    results = [trace(path) for path in args.brief]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
