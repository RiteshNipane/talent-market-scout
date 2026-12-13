"""Keep cached response files and the free evaluation budget consistent."""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from ..config import ADZUNA_PER_MINUTE, CACHE_HOURS, MAX_LIVE_CALLS_PER_RUN


def evaluation_limit() -> int:
    """Enforce the evaluation ceiling even if the environment requests a larger value."""
    try:
        limit = int(os.getenv("ADZUNA_CALL_LIMIT", "25"))
    except ValueError:
        raise ValueError("ADZUNA_CALL_LIMIT must be an integer from 0 to 25") from None
    if not 0 <= limit <= 25:
        raise ValueError("ADZUNA_CALL_LIMIT must be between 0 and 25")
    return limit


def remaining_evaluation_calls(folder: Path) -> int:
    """Report local reservations without creating a database during an offline run."""
    limit = evaluation_limit()
    path = folder / "evaluation.sqlite3"
    if not path.is_file():
        return limit
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        used = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
    return max(0, limit - used)


def reserve_evaluation_call(folder: Path, now: float | None = None) -> None:
    """Account for every HTTP attempt before sending, including simultaneous retries."""
    limit = evaluation_limit()
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "evaluation.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS calls (attempt INTEGER PRIMARY KEY)")
        if "sent_at" not in {row[1] for row in db.execute("PRAGMA table_info(calls)")}:
            # Old reservations count towards the total but have no recorded send time.
            db.execute("ALTER TABLE calls ADD COLUMN sent_at REAL")
        used = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        if used >= limit:
            raise ValueError(
                "Local Adzuna evaluation allowance exhausted. Cached pages still work."
            )
        stamp = time.time() if now is None else now
        recent = db.execute(
            "SELECT COUNT(*) FROM calls WHERE sent_at > ?", (stamp - 60,)
        ).fetchone()[0]
        if recent >= ADZUNA_PER_MINUTE:
            raise ValueError("Local Adzuna limit of five attempts per minute reached.")
        db.execute("INSERT INTO calls (sent_at) VALUES (?)", (stamp,))


def reserve_source_call(
    folder: Path,
    run_id: str,
    source: str,
    now: float | None = None,
    *,
    include_adzuna_budget: bool = True,
    limit: int | None = None,
) -> None:
    """Reserve one real HTTP attempt atomically against source and Adzuna budgets."""
    if not run_id:
        raise ValueError("A graph thread ID is required for the live-call budget.")
    limit = MAX_LIVE_CALLS_PER_RUN if limit is None else limit
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "evaluation.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS calls (attempt INTEGER PRIMARY KEY)")
        if "sent_at" not in {row[1] for row in db.execute("PRAGMA table_info(calls)")}:
            db.execute("ALTER TABLE calls ADD COLUMN sent_at REAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS run_calls ("
            "run_id TEXT NOT NULL, source TEXT NOT NULL, attempts INTEGER NOT NULL, "
            "PRIMARY KEY (run_id, source))"
        )
        used = db.execute(
            "SELECT attempts FROM run_calls WHERE run_id = ? AND source = ?",
            (run_id, source),
        ).fetchone()
        if used and used[0] >= limit:
            raise ValueError(f"{source.title()} per-run live-call budget exhausted.")

        stamp = time.time() if now is None else now
        if source == "adzuna" and include_adzuna_budget:
            allowance = evaluation_limit()
            sent = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            if sent >= allowance:
                raise ValueError("Local Adzuna evaluation allowance exhausted.")
            recent = db.execute(
                "SELECT COUNT(*) FROM calls WHERE sent_at > ?", (stamp - 60,)
            ).fetchone()[0]
            if recent >= ADZUNA_PER_MINUTE:
                raise ValueError("Local Adzuna limit of five attempts per minute reached.")
            db.execute("INSERT INTO calls (sent_at) VALUES (?)", (stamp,))

        db.execute(
            "INSERT INTO run_calls (run_id, source, attempts) VALUES (?, ?, 1) "
            "ON CONFLICT(run_id, source) DO UPDATE SET attempts = attempts + 1",
            (run_id, source),
        )


def remaining_source_calls(folder: Path, run_id: str, source: str) -> int:
    """Return this thread's remaining HTTP-attempt allowance without creating storage."""
    path = folder / "evaluation.sqlite3"
    if not path.is_file():
        return MAX_LIVE_CALLS_PER_RUN
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'run_calls'"
        ).fetchone()
        if not exists:
            return MAX_LIVE_CALLS_PER_RUN
        row = db.execute(
            "SELECT attempts FROM run_calls WHERE run_id = ? AND source = ?",
            (run_id, source),
        ).fetchone()
    return max(0, MAX_LIVE_CALLS_PER_RUN - (row[0] if row else 0))


def page_path(folder: Path, country: str, page: int, params: dict) -> Path:
    """Keep credentials out of both cache keys and filenames."""
    key = json.dumps([country, page, params], sort_keys=True).encode()
    return folder / (hashlib.sha256(key).hexdigest() + ".json")


def source_page_path(folder: Path, source: str, country: str, page: int, params: dict) -> Path:
    """Namespace normalized queries and retain radius and lookback to distinguish widenings."""
    normal = {
        k: " ".join(v.casefold().split()) if isinstance(v, str) else v for k, v in params.items()
    }
    return page_path(folder / source, country.casefold(), page, normal)


def cached_page(folder: Path, country: str, page: int, params: dict, offline: bool) -> dict | None:
    """Read current and legacy Adzuna pages, including the two original sample searches."""
    paths = [
        source_page_path(folder, "adzuna", country, page, params),
        page_path(folder, country, page, params),
    ]
    # The old cache hashes original casing and cannot be indexed from a filename.
    canonical = params | {k: " ".join(params[k].split()).title() for k in ("what", "where")}
    paths.append(page_path(folder, country, page, canonical))
    for path in dict.fromkeys(paths):
        data = read_page(path, allow_stale=offline)
        if data is not None:
            return data
    return None


def read_page(path: Path, *, allow_stale: bool = False) -> dict | None:
    """Treat invalid or stale data as a miss so a later fetch can repair it."""
    try:
        if allow_stale or time.time() - path.stat().st_mtime < CACHE_HOURS * 3600:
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
