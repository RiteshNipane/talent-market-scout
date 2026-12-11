import os
from pathlib import Path

from dotenv import load_dotenv

COUNTRY_CURRENCY = {"in": "INR", "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD",
                    "de": "EUR", "fr": "EUR", "nl": "EUR", "at": "EUR", "be": "EUR",
                    "it": "EUR", "br": "BRL", "mx": "MXN", "nz": "NZD", "pl": "PLN",
                    "sg": "SGD", "za": "ZAR", "ch": "CHF", "es": "EUR"}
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
        "provider": os.getenv("LLM_PROVIDER", "anthropic"),
        "strong": os.getenv("LLM_MODEL_STRONG", "claude-sonnet-5-5"),
        "fast": os.getenv("LLM_MODEL_FAST", "claude-haiku-5-5"),
        "fallback": os.getenv("LLM_MODEL_FALLBACK") or None,
    }
