"""Search Jooble in the two configured countries and normalize its job snippets."""

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ...config import COUNTRY_CURRENCY, HTTP_ATTEMPTS, HTTP_TIMEOUT, MAX_WAIT
from ...schemas import Posting
from ..cache import read_page, save_page, source_page_path
from ..records import clean
from ..transport import TemporaryFailure
from .salary import parse_salary

JOOBLE_MARKETS = {
    "in": ("in.jooble.org", "JOOBLE_INDIA_API_KEY"),
    "us": ("jooble.org", "JOOBLE_API_KEY"),
}


@dataclass
class JoobleSource:
    """Use a country-specific endpoint and keep credentials out of audit/cache data."""

    folder: Path
    log: dict
    post: Callable = httpx.post
    sleep: Callable = time.sleep
    credentials: dict[str, str] | None = None
    offline: bool = False

    def search(self, query: str, location: str, country: str, page: int) -> list[Posting]:
        """Read the source cache first, then make a bounded live request if allowed."""
        country = country.casefold()
        if country not in JOOBLE_MARKETS:
            raise ValueError("Jooble supports only India and US markets in this adapter.")
        domain, key_name = JOOBLE_MARKETS[country]
        params = {"keywords": query, "location": location, "page": page}
        self.log.update(source="jooble", country=country, query=params)
        cache = source_page_path(self.folder, "jooble", country, page, params)
        data = read_page(cache, allow_stale=self.offline)
        cache_hit = data is not None
        if data is None:
            if self.offline:
                raise ValueError("No matching cached Jooble page for this offline search.")
            key = (self.credentials or {}).get(key_name) or os.getenv(key_name, "").strip()
            if not key:
                raise ValueError(f"Missing {key_name} for Jooble {country.upper()} search.")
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
        self.log["http_attempts"] += 1
        try:
            response = self.post(
                url,
                json=params,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=HTTP_TIMEOUT,
            )
        except httpx.TransportError as exc:
            raise httpx.TransportError(type(exc).__name__) from None
        status = response.status_code
        if 500 <= status <= 599:
            raise TemporaryFailure(f"Jooble HTTP {status}")
        if status == 429:
            # Jooble's 429 is a daily quota response, so retrying would spend more calls.
            raise ValueError("Jooble HTTP 429 (daily request limit reached).")
        if status != 200:
            raise ValueError(f"Jooble HTTP {status}")
        try:
            data = response.json()
        except ValueError:
            raise ValueError("Jooble returned invalid JSON.") from None
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise ValueError("Unexpected Jooble response shape.")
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
    return Posting(
        id=f"jooble:{job_id}",
        source="jooble",
        salary_source="listed" if listed else "none",
        title=title,
        company=clean(row.get("company")),
        location=clean(row.get("location")) or requested_location,
        description=clean(row.get("snippet")),
        created=str(row.get("updated") or ""),
        salary_period=salary.period,
        salary_currency=salary.currency,
        salary_min=salary.minimum,
        salary_max=salary.maximum,
        disclosed=listed,
    )
