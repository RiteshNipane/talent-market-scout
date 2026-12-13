"""Retrieve a single Adzuna search page with a bounded transport retry budget."""

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from .cache import cached_page, reserve_evaluation_call, save_page, source_page_path
from ..config import HTTP_ATTEMPTS, HTTP_TIMEOUT, MAX_WAIT
from .diagnostics import elapsed_ms, record_attempt, scrub


class TemporaryFailure(Exception):
    """Only a timeout, rate limit or server failure should consume another attempt."""


def request_page(
    url: str,
    query: dict,
    get: Callable,
    folder: Path,
    log: dict,
    reserve: Callable[[Path], None],
    credentials: dict | None = None,
) -> dict:
    """Discard HTTP exception URLs because the provider authenticates via query parameters."""
    started = perf_counter()
    try:
        reserve(folder)
    except ValueError as exc:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="budget",
            location=query.get("where", ""),
            error_body=exc,
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise ValueError(scrub(exc, credentials)) from None
    log["http_attempts"] += 1
    # httpx INFO logging includes the full URL, including Adzuna credentials.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        response = get(
            url, params=query, timeout=HTTP_TIMEOUT, headers={"Accept": "application/json"}
        )
    except httpx.TimeoutException as exc:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="timeout",
            location=query.get("where", ""),
            error_body=type(exc).__name__,
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise httpx.TimeoutException("Adzuna request timed out") from None
    except httpx.TransportError as exc:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="http_error",
            location=query.get("where", ""),
            error_body=f"{type(exc).__name__}: {exc}",
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise httpx.TransportError(type(exc).__name__) from None
    status = response.status_code
    body = getattr(response, "text", "") if status != 200 else ""
    if status == 429 or 500 <= status <= 599:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="budget" if status == 429 else "http_error",
            location=query.get("where", ""),
            http_status=status,
            error_body=body,
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise TemporaryFailure(f"Adzuna HTTP {status}")
    if status != 200:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="http_error",
            location=query.get("where", ""),
            http_status=status,
            error_body=body,
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise ValueError(f"Adzuna HTTP {status}: {scrub(body, credentials)}")
    try:
        data = response.json()
    except ValueError:
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="http_error",
            location=query.get("where", ""),
            http_status=status,
            error_body=getattr(response, "text", "Invalid JSON"),
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise ValueError("Adzuna returned invalid JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        record_attempt(
            log,
            source="adzuna",
            country=log["country"],
            page=log["page"],
            outcome="http_error",
            location=query.get("where", ""),
            http_status=status,
            error_body=getattr(response, "text", "Unexpected Adzuna response shape")
            or "Unexpected Adzuna response shape",
            duration_ms=elapsed_ms(started),
            credentials=credentials,
        )
        raise ValueError("Unexpected Adzuna response shape")
    result_count = len(data["results"])
    record_attempt(
        log,
        source="adzuna",
        country=log["country"],
        page=log["page"],
        outcome="ok" if result_count else "empty",
        location=query.get("where", ""),
        http_status=status,
        result_count=result_count,
        duration_ms=elapsed_ms(started),
        credentials=credentials,
    )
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
        record_attempt(
            log,
            source="adzuna",
            country=country,
            page=page,
            outcome="cache_hit",
            location=params.get("where", ""),
            result_count=len(data["results"]),
        )
        return data["results"]
    if offline:
        if (country, params["what"].casefold(), params["where"].casefold(), page) == (
            "in",
            "data analyst",
            "bangalore",
            1,
        ):
            log["fixture"] = True
            fixture = Path(__file__).resolve().parents[1] / "fixture.json"
            results = json.loads(fixture.read_text(encoding="utf8"))["results"]
            record_attempt(
                log,
                source="adzuna",
                country=country,
                page=page,
                outcome="cache_hit",
                location=params.get("where", ""),
                result_count=len(results),
            )
            return results
        raise ValueError("No matching cached Adzuna page for this offline search.")
    auth = credentials or {key: os.getenv("ADZUNA_" + key.upper()) for key in ("app_id", "app_key")}
    if not all(auth.values()):
        record_attempt(
            log,
            source="adzuna",
            country=country,
            page=page,
            outcome="http_error",
            location=params.get("where", ""),
            error_body="Missing Adzuna credentials",
        )
        raise ValueError("Missing Adzuna credentials")
    retry = Retrying(
        stop=stop_after_attempt(HTTP_ATTEMPTS),
        wait=wait_exponential(max=MAX_WAIT),
        retry=retry_if_exception_type((httpx.TransportError, TemporaryFailure)),
        sleep=sleep,
        reraise=True,
    )
    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
    data = retry(request_page, url, params | auth, get, folder, log, reserve, auth)
    save_page(path, data)
    return data["results"]
