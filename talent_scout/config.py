import os
from pathlib import Path

from dotenv import load_dotenv

# Jooble is India-only; other configured markets route through Adzuna's country path.
ADZUNA_COUNTRY_CURRENCY = {
    "us": "USD",
    "gb": "GBP",
    "au": "AUD",
    "ca": "CAD",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "be": "EUR",
    "at": "EUR",
    "ch": "CHF",
    "it": "EUR",
    "es": "EUR",
    "pl": "PLN",
    "sg": "SGD",
    "nz": "NZD",
    "za": "ZAR",
    "br": "BRL",
    "mx": "MXN",
}
COUNTRY_CURRENCY = {"in": "INR", **ADZUNA_COUNTRY_CURRENCY}
# More than two follow-ups is disruptive during an interactive interview.
MAX_QUESTIONS = 2
# Limit the model's page requests per widening.
MAX_CALLS = 6
# Keep a niche search from expanding without bound.
MAX_RETRIES = 2
# A short batch fits the extraction model's token budget.
BATCH_SIZE = 40
# Bound worst-case work per market brief.
MAX_ANALYSED = 500
# Reuse pages within a demo day while limiting stale results.
CACHE_HOURS = 12
# Confidence combines minimum support with coverage in the analysed sample.
HIGH_N = 30
MEDIUM_N = 10
HIGH_COVERAGE = 0.60
MEDIUM_COVERAGE = 0.30
# Request up to 50 listings in a single quota unit.
PAGE_SIZE = 50
# Limit live provider HTTP attempts per source and graph thread, including retries.
# Ten allows the observed five-title India search (5 pages across 5 planned title variants)
# plus bounded fallback/retry headroom. Enforced per (run_id, source) in tools/cache.py.
MAX_LIVE_CALLS_PER_RUN = 10
# Cap actual Adzuna HTTP attempts in any rolling minute across this workspace.
ADZUNA_PER_MINUTE = 5
# Retry temporary transport failures twice after the initial attempt.
HTTP_ATTEMPTS = 3
# Release a worker promptly during a source outage.
HTTP_TIMEOUT = 12
# Cap the exponential wait before another source request.
MAX_WAIT = 8
# Assume full-time equivalent hours only for explicitly hourly amounts.
HOURS_PER_YEAR = 2080
# Five paid days per week across 52 weeks, matching the hourly convention.
DAYS_PER_YEAR = 260
MONTHS_PER_YEAR = 12
# Broad sanity ceilings reject unit mismatches before IQR filtering.
DAILY_CEILING = {"INR": 80000, "default": 8000}
ANNUAL_CEILING = {"INR": 100_000_000, "default": 10_000_000}
# Illustrative fixed reporting assumptions (currency units per USD), never live FX quotes.
FX_PER_USD = {"USD": 1.0, "INR": 85.0, "GBP": 0.8, "EUR": 0.95}
# Limit the appendix while calculating skill breadth on the complete vocabulary.
TOP_SKILLS = 15
# An ambiguous small amount may be hourly or monthly; exclude it from the annual band.
ANNUAL_FLOOR = {"INR": 150000, "default": 15000}
# Very large periodic values often indicate a period hint attached to an annualized amount.
HOURLY_CEILING = {"INR": 10000, "default": 1000}
MONTHLY_CEILING = {"INR": 2000000, "default": 100000}
# Tukey's conventional fence removes extreme pay observations in a nondegenerate sample.
IQR_FENCE = 1.5
# Require a near-exact match to avoid equating different skills and unrelated vacancies.
SKILL_SIMILARITY = 94
TITLE_SIMILARITY = 93
SNIPPET_SIMILARITY = 95
# Fixed market-signal cutoffs for the demand-side outlook; never use the user's search target.
OUTLOOK_MIN_RELEVANT = 30
OUTLOOK_HIGH_VOLUME = 100
OUTLOOK_BROAD_EMPLOYER_COUNT = 10
OUTLOOK_BROAD_EMPLOYER_SHARE = 50
OUTLOOK_HIGH_RECENCY_SHARE = 50
OUTLOOK_HIGH_DISCLOSURE_SHARE = 30
OUTLOOK_SENIOR_SHARE = 0.5
OUTLOOK_HARD_TO_FILL_SIGNALS = 4
OUTLOOK_FAVOURABLE_MAX_SIGNALS = 1
MIN_SKILL_BREADTH = 3
# A lead skill needs repeated support or a meaningful share of the relevant sample.
MIN_SKILL_POSTINGS = 3
MIN_SKILL_SHARE = 0.10
ROOT = Path(__file__).resolve().parents[1]


# Share each provider's limiter across all nodes in a process. These are local ceilings.
PROVIDER_RPM = {"gemini": 10, "groq": 20, "nvidia": 30}
# Per-call output budgets make the faster extraction tier affordable.
TOKEN_LIMIT = {
    "intake": 1024,
    "plan_search": 1024,
    "fetch_agent": 512,
    "analyze_batch": 8192,
    "write_brief": 4096,
}
# Multiple pages may contribute to a batch, but only three workers may call models at once.
CONCURRENCY = 3
# Retry transient model failures once before trying the next configured adapter.
MODEL_ATTEMPTS = 2
# A failed provider should release its worker within a minute.
TIMEOUT = 60


def offline_enabled() -> bool:
    """Read the same offline setting for the CLI, UI and programmatic graph."""
    load_dotenv(ROOT / ".env")
    return os.getenv("OFFLINE") == "1"


def browser_intake_enabled() -> bool:
    """Keep WebLLM opt-in because browser GPU support varies by device."""
    load_dotenv(ROOT / ".env")
    return os.getenv("BROWSER_INTAKE", "0") == "1"


def llm_cache_enabled() -> bool:
    """Cache model responses by default; set LLM_CACHE=0 or use --no-cache to bypass."""
    load_dotenv(ROOT / ".env")
    return os.getenv("LLM_CACHE", "1") != "0"


def analysis_cache_enabled() -> bool:
    """Reuse posting analyses across runs unless explicitly disabled."""
    load_dotenv(ROOT / ".env")
    return os.getenv("ANALYSIS_CACHE", "1") != "0"


def analyze_title_filter_enabled() -> bool:
    """Keep cheap title filtering on by default to reduce extraction input."""
    load_dotenv(ROOT / ".env")
    return os.getenv("ANALYZE_ONLY_TITLE_MATCHES", "1") != "0"


def snippet_max_chars() -> int:
    """Bound listing evidence sent to the model, with a safe default of 500 characters."""
    load_dotenv(ROOT / ".env")
    return max(0, int(os.getenv("SNIPPET_MAX_CHARS", "500")))


def analysis_cap() -> int:
    """Apply the 500 posting ceiling or the 60 posting demo cap."""
    load_dotenv(ROOT / ".env")
    configured = max(
        1, min(500, int(os.getenv("MAX_ANALYSED_POSTINGS", "500"))))
    return min(configured, 60) if os.getenv("DEV_MODE") == "1" else configured


def max_tokens_per_run() -> int | None:
    """Return the optional soft token budget; an unset or zero value disables it."""
    load_dotenv(ROOT / ".env")
    value = int(os.getenv("MAX_TOKENS_PER_RUN", "0"))
    return value if value > 0 else None


def writer_provider_status() -> dict[str, object]:
    """Report writer key names and provider availability without reading values into output."""
    load_dotenv(ROOT / ".env")
    # NVIDIA is the preferred writer; other nodes still require the opt-in flag.
    enabled = ["nvidia", "gemini", "groq"]
    configured = [provider for provider in enabled if os.getenv(
        f"{provider.upper()}_API_KEY")]
    missing = [
        f"{provider.upper()}_API_KEY" for provider in enabled if provider not in configured]
    return {
        "available": bool(configured),
        "configured_providers": configured,
        "missing_keys": missing,
        "key_variables": [f"{provider.upper()}_API_KEY" for provider in enabled],
        "model_overrides": [f"{provider.upper()}_WRITE_BRIEF_MODEL" for provider in enabled],
    }


def missing_keys() -> list[str]:
    """Identify missing inputs without reading secret values into a run log."""
    if offline_enabled():
        return []
    adzuna_ready = all(os.getenv(k)
                       for k in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY"))
    jooble_ready = bool(os.getenv("JOOBLE_INDIA_API_KEY"))
    missing = [] if adzuna_ready or jooble_ready else ["a configured jobs source"]
    writer_status = writer_provider_status()
    if not writer_status["available"]:
        providers = writer_status["key_variables"]
        missing.append(" or ".join(providers))
    return missing
