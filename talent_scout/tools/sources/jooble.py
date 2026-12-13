"""Search Jooble India and normalize its job snippets."""

import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ...config import COUNTRY_CURRENCY, HTTP_ATTEMPTS, HTTP_TIMEOUT, MAX_WAIT
from ...schemas import Posting
from ..cache import read_page, save_page, source_page_path
from ..diagnostics import elapsed_ms, record_attempt
from ..records import clean
from ..transport import TemporaryFailure
from .salary import parse_salary

JOOBLE_MARKETS = {
    "in": ("in.jooble.org", "JOOBLE_INDIA_API_KEY"),
}


@dataclass
class JoobleSource:
    """Use the India endpoint and keep credentials out of audit/cache data."""

    folder: Path
    log: dict
    post: Callable = httpx.post
    sleep: Callable = time.sleep
    credentials: dict[str, str] | None = None
    offline: bool = False
    reserve: Callable[[Path], None] = lambda _folder: None

    def search(self, query: str, location: str, country: str, page: int) -> list[Posting]:
        """Read the source cache first, then make a bounded live request if allowed."""
        country = country.casefold()
        if country not in JOOBLE_MARKETS:
            raise ValueError("Jooble supports only India in this configuration.")
        domain, key_name = JOOBLE_MARKETS[country]
        params = {"keywords": query, "location": location, "page": page}
        self.log.update(source="jooble", country=country, query=params)
        cache = source_page_path(self.folder, "jooble", country, page, params)
        data = read_page(cache, allow_stale=self.offline)
        cache_hit = data is not None
        if cache_hit:
            record_attempt(
                self.log,
                source="jooble",
                country=country,
                page=page,
                outcome="cache_hit",
                location=location,
                result_count=len(data["results"]),
                credentials=self.credentials,
            )
        if data is None:
            if self.offline:
                raise ValueError("No matching cached Jooble page for this offline search.")
            key = (self.credentials or {}).get(key_name) or os.getenv(key_name, "").strip()
            if not key:
                record_attempt(
                    self.log,
                    source="jooble",
                    country=country,
                    page=page,
                    outcome="http_error",
                    location=location,
                    error_body=f"{key_name} is not configured",
                    credentials=self.credentials,
                )
                raise ValueError(f"Missing {key_name} for Jooble India search.")
            response = self._request(f"https://{domain}/api/{key}", params)
            # Store the source rows under the common cache key used by both providers.
            data = {"results": response["jobs"], "totalCount": response.get("totalCount", 0)}
            save_page(cache, data)
        if cache_hit:
            self.log["cache_hit"] = True
        jobs = data["results"]
        postings = []
        for job in jobs:
            try:
                postings.append(parse_jooble_job(job, country, location))
            except (AttributeError, TypeError, ValueError):
                self.log["skipped"] += 1
        self.log["raw"] = len(jobs)
        return postings

    def _request(self, url: str, params: dict) -> dict:
        """Retry only transport/5xx failures and never expose the key-bearing URL."""
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        retry = Retrying(
            stop=stop_after_attempt(HTTP_ATTEMPTS),
            wait=wait_exponential(max=MAX_WAIT),
            retry=retry_if_exception_type((httpx.TransportError, TemporaryFailure)),
            sleep=self.sleep,
            reraise=True,
        )
        return retry(self._request_once, url, params)

    def _request_once(self, url: str, params: dict) -> dict:
        """Send one attempt without putting the secret URL in logs or error text."""
        started = time.perf_counter()
        loc = str(params.get("location", ""))
        try:
            self.reserve(self.folder)
        except ValueError as exc:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="budget",
                location=loc,
                error_body=exc,
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise
        self.log["http_attempts"] += 1
        try:
            response = self.post(
                url,
                json=params,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=HTTP_TIMEOUT,
            )
        except httpx.TimeoutException as exc:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="timeout",
                location=loc,
                error_body=type(exc).__name__,
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise httpx.TimeoutException("Jooble request timed out") from None
        except httpx.TransportError as exc:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="http_error",
                location=loc,
                error_body=f"{type(exc).__name__}: {exc}",
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise httpx.TransportError(type(exc).__name__) from None
        status = response.status_code
        body = getattr(response, "text", "") if status != 200 else ""
        if 500 <= status <= 599:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="http_error",
                location=loc,
                http_status=status,
                error_body=body,
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise TemporaryFailure(f"Jooble HTTP {status}")
        if status == 429:
            # Jooble's 429 is a daily quota response, so retrying would spend more calls.
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="budget",
                location=loc,
                http_status=status,
                error_body=body,
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise ValueError("Jooble HTTP 429 (daily request limit reached).")
        if status != 200:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="http_error",
                location=loc,
                http_status=status,
                error_body=body,
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise ValueError(f"Jooble HTTP {status}")
        try:
            data = response.json()
        except ValueError:
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="http_error",
                location=loc,
                http_status=status,
                error_body=getattr(response, "text", "Invalid JSON"),
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise ValueError("Jooble returned invalid JSON.") from None
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            record_attempt(
                self.log,
                source="jooble",
                country=self.log["country"],
                page=self.log["page"],
                outcome="http_error",
                location=loc,
                http_status=status,
                error_body=getattr(response, "text", "") or "Unexpected Jooble response shape",
                duration_ms=elapsed_ms(started),
                credentials=self.credentials,
            )
            raise ValueError("Unexpected Jooble response shape.")
        result_count = len(data["jobs"])
        record_attempt(
            self.log,
            source="jooble",
            country=self.log["country"],
            page=self.log["page"],
            outcome="ok" if result_count else "empty",
            location=loc,
            http_status=status,
            result_count=result_count,
            duration_ms=elapsed_ms(started),
            credentials=self.credentials,
        )
        return data


def parse_jooble_job(row: dict, country: str, requested_location: str) -> Posting:
    """Map a documented Jooble result to source-prefixed evidence."""
    raw_id = row.get("id")
    job_id = str(raw_id if raw_id is not None else "").strip()
    title = clean(row.get("title"))
    if not job_id or not title:
        raise ValueError("Jooble job is missing its ID or title.")
    salary = parse_salary(row.get("salary"), COUNTRY_CURRENCY.get(country, ""))
    listed = salary.minimum is not None
    # Keep Jooble snippet punctuation readable even if spaces are collapsed.
    desc = re.sub(r"\s+", " ", clean(row.get("snippet"))).strip()
    return Posting(
        id=f"jooble:{job_id}",
        source="jooble",
        salary_source="listed" if listed else "none",
        title=title,
        company=clean(row.get("company")),
        location=clean(row.get("location")) or requested_location,
        description=desc,
        created=str(row.get("updated") or ""),
        salary_period=salary.period,
        salary_currency=salary.currency,
        salary_min=salary.minimum,
        salary_max=salary.maximum,
        disclosed=listed,
    )
