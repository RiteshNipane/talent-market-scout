"""Contract shared by job listing providers."""

from typing import Protocol

from ...schemas import Posting


class JobSource(Protocol):
    """Return one page of postings for the requested market."""

    def search(self, query: str, location: str, country: str, page: int) -> list[Posting]:
        """Fetch one page, preserving source identity for the evidence ledger."""
        ...
