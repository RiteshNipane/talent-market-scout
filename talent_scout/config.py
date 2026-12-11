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


def settings():
    load_dotenv(ROOT / ".env")
    return {
        "provider": os.getenv("LLM_PROVIDER", "openai"),
        "strong": os.getenv("LLM_MODEL_STRONG", "gpt-6.2-sol"),
        "fast": os.getenv("LLM_MODEL_FAST", "gpt-6-luna"),
        "fallback": os.getenv("LLM_MODEL_FALLBACK") or None,
    }


def missing_keys():
    config = settings()
    keys = ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]
    if config["provider"] == "openai":
        keys.append("OPENAI_API_KEY")
    return [key for key in keys if not os.getenv(key)]
