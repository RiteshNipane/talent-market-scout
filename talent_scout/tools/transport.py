"""Retrieve a single Adzuna search page with a bounded transport retry budget."""

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from .cache import cached_page, reserve_evaluation_call, save_page, source_page_path
from ..config import HTTP_ATTEMPTS, HTTP_TIMEOUT, MAX_WAIT


class TemporaryFailure(Exception):
    """Only a timeout, rate limit or server failure should consume another attempt."""


def request_page(
    url: str, query: dict, get: Callable, folder: Path, log: dict, reserve: Callable[[Path], None]
) -> dict:
    """Discard HTTP exception URLs because the provider authenticates via query parameters."""
    reserve(folder)
    log["http_attempts"] += 1
    # httpx INFO logging includes the full URL, including Adzuna credentials.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    response = get(url, params=query, timeout=HTTP_TIMEOUT, headers={"Accept": "application/json"})
    status = response.status_code
    if status == 429 or 500 <= status <= 599:
        raise TemporaryFailure(f"Adzuna HTTP {status}")
    if status != 200:
        raise ValueError(f"Adzuna HTTP {status}")
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("Unexpected Adzuna response shape")
    return data


def retrieve(
    log: dict,
    folder: Path,
    get: Callable,
    sleep: Callable,
    credentials: dict | None,
    offline: bool = False,
    reserve: Callable[[Path], None] = reserve_evaluation_call,
) -> list[dict]:
    """Reuse fresh pages before spending a call or requiring source credentials."""
    country, page, params = log["country"], log["page"], log["query"]
    path = source_page_path(folder, "adzuna", country, page, params)
    data = cached_page(folder, country, page, params, offline)
    if data is not None:
        log["cache_hit"] = True
        return data["results"]
    if offline:
        if (country, params["what"].casefold(), params["where"].casefold(), page) == (
            "gb",
            "javascript developer",
            "marlow",
            1,
        ):
            log["fixture"] = True
            fixture = Path(__file__).resolve().parents[1] / "fixture.json"
            return json.loads(fixture.read_text(encoding="utf8"))["results"]
        raise ValueError("No matching cached Adzuna page for this offline search.")
    auth = credentials or {key: os.getenv("ADZUNA_" + key.upper()) for key in ("app_id", "app_key")}
    if not all(auth.values()):
        raise ValueError("Missing Adzuna credentials")
    retry = Retrying(
        stop=stop_after_attempt(HTTP_ATTEMPTS),
        wait=wait_exponential(max=MAX_WAIT),
        retry=retry_if_exception_type((httpx.TransportError, TemporaryFailure)),
        sleep=sleep,
        reraise=True,
    )
    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
    data = retry(request_page, url, params | auth, get, folder, log, reserve)
    save_page(path, data)
    return data["results"]
