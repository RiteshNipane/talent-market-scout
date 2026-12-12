"""Keep cached response files and the free evaluation budget consistent."""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from ..config import CACHE_HOURS


def reserve_evaluation_call(folder: Path) -> None:
    """Reserve a transport attempt atomically before it can consume evaluation quota."""
    # Reserve before sending so timeouts and simultaneous CLI/UI searches both count.
    try:
        limit = int(os.getenv("ADZUNA_CALL_LIMIT", "25"))
    except ValueError:
        raise ValueError("ADZUNA_CALL_LIMIT must be an integer from 0 to 25") from None
    if not 0 <= limit <= 25:
        raise ValueError("ADZUNA_CALL_LIMIT must be between 0 and 25")
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "evaluation.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS calls (attempt INTEGER PRIMARY KEY)")
        used = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        if used >= limit:
            raise ValueError(
                "Local Adzuna evaluation allowance exhausted. Cached pages still work."
            )
        db.execute("INSERT INTO calls DEFAULT VALUES")


def page_path(folder: Path, country: str, page: int, params: dict) -> Path:
    """Keep credentials out of both cache keys and filenames."""
    key = json.dumps([country, page, params], sort_keys=True).encode()
    return folder / (hashlib.sha256(key).hexdigest() + ".json")


def read_page(path: Path) -> dict | None:
    """Treat invalid or stale data as a miss so a later fetch can repair it."""
    try:
        if time.time() - path.stat().st_mtime < CACHE_HOURS * 3600:
            data = json.loads(path.read_text(encoding="utf8"))
            if isinstance(data, dict) and isinstance(data.get("results"), list):
                return data
    except (ValueError, OSError):
        return None
    return None


def save_page(path: Path, data: dict) -> None:
    """Publish only a completely written response."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as tmp:
        json.dump(data, tmp)
    os.replace(tmp.name, path)
