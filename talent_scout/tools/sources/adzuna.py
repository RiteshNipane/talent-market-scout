"""Translate a market query to an Adzuna page and its source evidence."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ...config import PAGE_SIZE
from ...schemas import Posting
from ..records import parse_posting
from ..cache import reserve_evaluation_call
from ..transport import retrieve


@dataclass
class AdzunaSource:
    """Keep audit data local to one tool call so simultaneous pages cannot mix."""

    folder: Path
    log: dict
    get: Callable
    sleep: Callable
    credentials: dict | None = None
    offline: bool = False
    reserve: Callable[[Path], None] = reserve_evaluation_call

    def search(self, query: str, location: str, country: str, page: int) -> list[Posting]:
        """Translate one response while tolerating malformed individual ads."""
        self.log.update(title=query, page=page, country=country, source="adzuna")
        self.log["query"].update(what=query, where=location, results_per_page=PAGE_SIZE)
        raw = retrieve(
            self.log,
            self.folder,
            self.get,
            self.sleep,
            self.credentials,
            self.offline,
            self.reserve,
        )
        self.log["raw"] = len(raw)
        postings = []
        for item in raw:
            try:
                postings.append(parse_posting(item))
            except (TypeError, ValueError, AttributeError):
                self.log["skipped"] += 1
        return postings
