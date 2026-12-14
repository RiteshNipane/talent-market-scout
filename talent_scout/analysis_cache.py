"""Persistent cache for independently analysed postings."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .config import ROOT
from .prompts import PROMPT_VERSIONS


def _key(posting_id: str, role: str) -> str:
    """Key facts by posting, normalized target role and analysis prompt revision."""
    identity = "\0".join((posting_id, role.strip().casefold(), PROMPT_VERSIONS["analyze_batch"]))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _connect() -> sqlite3.Connection:
    """Create the local cache file on demand and keep the table small and indexed."""
    path = Path(os.getenv("ANALYSIS_CACHE_PATH", ROOT / ".cache" / "posting_analyses.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS analyses (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return db


def get_analysis(posting_id: str, role: str) -> dict | None:
    """Return one saved analysis, treating cache I/O errors as a cold miss."""
    try:
        with closing(_connect()) as db:
            row = db.execute(
                "SELECT value FROM analyses WHERE key = ?", (_key(posting_id, role),)
            ).fetchone()
        return json.loads(row[0]) if row else None
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return None


def set_analysis(posting_id: str, role: str, value: dict) -> None:
    """Persist validated posting facts without allowing cache failures to fail a graph run."""
    try:
        with closing(_connect()) as db:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO analyses (key, value) VALUES (?, ?)",
                    (_key(posting_id, role), json.dumps(value, ensure_ascii=False)),
                )
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return
