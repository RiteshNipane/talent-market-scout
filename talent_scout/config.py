import os
from pathlib import Path

from dotenv import load_dotenv

COUNTRY_CURRENCY = {
    "in": "INR",
    "us": "USD",
    "gb": "GBP",
    "ca": "CAD",
    "au": "AUD",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "at": "EUR",
    "be": "EUR",
    "it": "EUR",
    "br": "BRL",
    "mx": "MXN",
    "nz": "NZD",
    "pl": "PLN",
    "sg": "SGD",
    "za": "ZAR",
    "ch": "CHF",
    "es": "EUR",
}
MAX_QUESTIONS = 2
MAX_CALLS = 6
MAX_RETRIES = 2
BATCH_SIZE = 40
MAX_ANALYSED = 500
CACHE_HOURS = 12
HIGH_N = 30
MEDIUM_N = 10
HIGH_COVERAGE = 0.60
MEDIUM_COVERAGE = 0.30
ROOT = Path(__file__).resolve().parents[1]



# Share each provider's limiter across all nodes in a process. These are local ceilings.
PROVIDER_RPM = {"gemini": 10, "groq": 20, "nvidia": 30}
# Per-call output budgets make the faster extraction tier affordable.
TOKEN_LIMIT = {"intake": 1024, "plan_search": 1024, "fetch_agent": 512,
               "analyze_batch": 8192, "write_brief": 2048}
# Multiple pages may contribute to a batch, but only three workers may call models at once.
CONCURRENCY = 3
# Retry transient model failures once before trying the next configured adapter.
MODEL_ATTEMPTS = 2
# A failed provider should release its worker within a minute.
TIMEOUT = 60


def missing_keys() -> list[str]:
    """Identify missing inputs without reading secret values into a run log."""
    load_dotenv(ROOT / ".env")
    missing = [k for k in ("ADZUNA_APP_ID","ADZUNA_APP_KEY") if not os.getenv(k)]
    if not any(os.getenv(k + "_API_KEY") for k in ("GEMINI","GROQ","NVIDIA")):
        missing.append("a configured model provider")
    return missing
