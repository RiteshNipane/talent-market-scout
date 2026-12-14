"""Build sanitized fetch diagnostics and human-readable run logs without leaking credentials."""

import json
import os
import re
import time
from urllib.parse import quote

from ..model_usage import format_token_usage_table

URL = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
BEARER = re.compile(r"(?i)\bBearer\s+[^\s,;\"']+")
SECRET_FIELD = re.compile(
    r"(?i)(api[_ -]?key|app[_ -]?(?:id|key)|token|secret)(\s*[\"']?\s*[:=]\s*[\"']?)[^,\s\"'}]+"
)


def key_label(source: str, country: str) -> str:
    """Name the credential slot, never its value."""
    return f"jooble_{country}" if source == "jooble" else "adzuna_app"


def _known_secrets(credentials: dict | None = None) -> list[str]:
    """Collect configured credential strings to scrub from diagnostics and outputs."""
    secrets = {str(item) for item in (credentials or {}).values() if item and len(str(item)) >= 4}
    secrets.update(
        value
        for name, value in os.environ.items()
        if value
        and len(value) >= 4
        and any(
            part in name.upper() for part in ("API_KEY", "APP_KEY", "APP_ID", "TOKEN", "SECRET")
        )
    )
    encoded = {quote(secret, safe="") for secret in secrets}
    return sorted(secrets | encoded, key=len, reverse=True)


def redact_secrets(value: object, credentials: dict | None = None) -> str:
    """Redact credential strings while preserving ordinary job text for dedupe audits."""
    text = str(value or "")
    for secret in _known_secrets(credentials):
        text = text.replace(secret, "[REDACTED]")
    return text


def scrub(value: object, credentials: dict | None = None, *, max_len: int = 200) -> str:
    """Remove configured secrets and URLs before text enters logs or terminal output."""
    text = str(value or "")
    text = URL.sub("[URL]", text)
    text = BEARER.sub("Bearer [REDACTED]", text)
    text = SECRET_FIELD.sub(r"\1\2[REDACTED]", text)
    for secret in _known_secrets(credentials):
        text = text.replace(secret, "[REDACTED]")
    cleaned = " ".join(text.split())
    return cleaned[:max_len] if max_len > 0 else cleaned


def record_attempt(
    log: dict,
    *,
    source: str,
    country: str,
    page: int,
    outcome: str,
    location: str = "",
    http_status: int | None = None,
    error_body: object = "",
    result_count: int | None = None,
    duration_ms: float = 0,
    credentials: dict | None = None,
) -> dict:
    """Append one sanitized cache, budget or HTTP outcome to this page's log."""
    attempt = {
        "source": source,
        "key_label": key_label(source, country),
        "location": scrub(location, credentials, max_len=120),
        "page": page,
        "outcome": outcome,
        "http_status": http_status,
        "error_body": scrub(error_body, credentials, max_len=200),
        "result_count": result_count,
        "fallback_target": None,
        "fallback_reason": "",
        "duration_ms": round(max(0, duration_ms), 2),
    }
    log.setdefault("attempts", []).append(attempt)
    return attempt


def elapsed_ms(started: float) -> float:
    """Measure a request with a monotonic clock."""
    return (time.perf_counter() - started) * 1000


def mark_fallback(
    log: dict,
    target: str,
    reason: str,
    *,
    credentials: dict | None = None,
    source: str | None = None,
    force: bool = False,
) -> None:
    """Attach a fallback decision to the attempts that triggered it without overwriting prior probes."""
    safe_reason = scrub(reason, credentials, max_len=200)
    log["fallback_reason"] = safe_reason
    match_source = source or log.get("source")
    for attempt in log.get("attempts", []):
        if attempt["source"] == match_source and (force or not attempt["fallback_target"]):
            attempt["fallback_target"] = target
            attempt["fallback_reason"] = safe_reason


def _scrub_nested(value: object, credentials: dict | None = None) -> object:
    """Recursively scrub strings inside structured audit payloads before persistence."""
    if isinstance(value, str):
        return scrub(value, credentials, max_len=0)
    if isinstance(value, list):
        return [_scrub_nested(item, credentials) for item in value]
    if isinstance(value, dict):
        return {k: _scrub_nested(v, credentials) for k, v in value.items()}
    return value


def sanitize_fetch_log(fetch_log: list[dict], credentials: dict | None = None) -> list[dict]:
    """Return a deep copy of fetch_log with secrets and URLs scrubbed from all fields."""
    return [_scrub_nested(entry, credentials) for entry in fetch_log]


def summarize_fetch_log(fetch_log: list[dict]) -> dict:
    """Summarize sources, live calls, cache hits, and remaining allowances across fetch_log."""
    sources: list[str] = []
    for entry in fetch_log:
        for attempt in entry.get("attempts", []):
            src = attempt.get("source")
            if src and src not in sources:
                sources.append(src)
        src = entry.get("source")
        if src and src not in sources:
            sources.append(src)
    last = fetch_log[-1] if fetch_log else {}
    return {
        "sources": sources,
        "live_calls": sum(entry.get("http_attempts", 0) for entry in fetch_log),
        "cache_hits": sum(1 for entry in fetch_log if entry.get("cache_hit")),
        "calls_remaining": dict(last.get("calls_remaining", {})),
        "run_calls_remaining": dict(last.get("run_calls_remaining", {})),
    }


def _cell(value: object) -> str:
    """Escape Markdown table pipe characters cleanly."""
    return " ".join(str(value if value is not None else "—").splitlines()).replace("|", "\\|")


def _attempt_rows(fetch_log: list[dict], credentials: dict | None = None) -> list[dict]:
    """Flatten fetch_log pages into sanitized attempt rows, falling back to page summaries."""
    rows: list[dict] = []
    for entry in fetch_log:
        attempts = entry.get("attempts") or []
        if attempts:
            for attempt in attempts:
                rows.append(
                    {
                        "source": attempt.get("source", entry.get("source", "")),
                        "key_label": attempt.get("key_label", ""),
                        "location": scrub(attempt.get("location", ""), credentials, max_len=80),
                        "page": attempt.get("page", entry.get("page", "")),
                        "outcome": attempt.get("outcome", ""),
                        "http_status": attempt.get("http_status"),
                        "result_count": attempt.get("result_count"),
                        "fallback_target": attempt.get("fallback_target") or "—",
                        "reason": scrub(
                            attempt.get("error_body") or attempt.get("fallback_reason") or "",
                            credentials,
                            max_len=200,
                        )
                        or "—",
                        "duration_ms": attempt.get("duration_ms", 0),
                    }
                )
        else:
            source = entry.get("source", "unknown")
            country = entry.get("country", "")
            query = entry.get("query") or {}
            rows.append(
                {
                    "source": source,
                    "key_label": key_label(source, country) if country else source,
                    "location": scrub(
                        query.get("location") or query.get("where") or "", credentials, max_len=80
                    ),
                    "page": entry.get("page", ""),
                    "outcome": (
                        "cache_hit"
                        if entry.get("cache_hit")
                        else ("http_error" if entry.get("error") else "ok")
                    ),
                    "http_status": None,
                    "result_count": entry.get("raw"),
                    "fallback_target": "—",
                    "reason": scrub(
                        entry.get("error") or entry.get("fallback_reason") or "",
                        credentials,
                        max_len=200,
                    )
                    or "—",
                    "duration_ms": 0,
                }
            )
    return rows


def format_attempt_table(fetch_log: list[dict], credentials: dict | None = None) -> str:
    """Format a sanitized Markdown table explaining every fetch attempt and fallback."""
    rows = _attempt_rows(fetch_log, credentials)
    if not rows:
        return "No fetch attempts were recorded."
    lines = [
        "| Source | Key label | Location | Page | Outcome | Status | Count | Fallback | Reason / Error | Duration (ms) |",
        "|---|---|---|---:|---|---:|---:|---|---|---:|",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(row["source"]),
                    _cell(row["key_label"]),
                    _cell(row["location"] or "—"),
                    _cell(row["page"]),
                    _cell(row["outcome"]),
                    _cell(row["http_status"]),
                    _cell(row["result_count"]),
                    _cell(row["fallback_target"]),
                    _cell(row["reason"]),
                    _cell(row["duration_ms"]),
                ]
            )
            + " |"
        )
    return "\n".join(lines)


def format_run_log(
    fetch_log: list[dict],
    *,
    status: str = "COMPLETE",
    case: str = "",
    reasons: list[str] | None = None,
    errors: list[str] | None = None,
    credentials: dict | None = None,
    model_calls: list[dict] | None = None,
) -> str:
    """Build run_log.md with clear status, source/budget summary, attempt table, and JSON."""
    clean_log = sanitize_fetch_log(fetch_log, credentials)
    summary = summarize_fetch_log(clean_log)
    title = f"# {status} — Fetch log" + (f" ({case})" if case else "")
    lines = [
        title,
        "",
        f"- **Status:** {status}",
        f"- **Sources:** {', '.join(summary['sources']) or 'none'}",
        f"- **Live calls:** {summary['live_calls']}",
        f"- **Cache hits:** {summary['cache_hits']}",
        f"- **Workspace Adzuna calls remaining:** {summary['calls_remaining'] or 'n/a'}",
        f"- **Per-run source calls remaining:** {summary['run_calls_remaining'] or 'n/a'}",
    ]
    if reasons:
        lines.extend(["", "## Refusal reasons", ""])
        lines.extend(f"- {scrub(r, credentials, max_len=240)}" for r in reasons)
    if errors:
        lines.extend(["", "## Errors", ""])
        lines.extend(f"- {scrub(e, credentials, max_len=240)}" for e in errors)
    lines.extend(["", "## Model token usage", "", format_token_usage_table(model_calls or [])])
    lines.extend(["", "## Attempts", "", format_attempt_table(clean_log, credentials)])
    lines.extend(
        ["", "## Raw fetch_log", "", "```json", json.dumps(clean_log, indent=2), "```", ""]
    )
    return "\n".join(lines)
