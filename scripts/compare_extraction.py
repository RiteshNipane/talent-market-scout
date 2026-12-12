"""Compare the FAST and STRONG models on identical cached postings from one provider."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any
from langchain_core.callbacks import get_usage_metadata_callback
from talent_scout.config import ROOT
from talent_scout.evidence import skill_name
from talent_scout.llm import candidates
from talent_scout.schemas import BatchAnalysis
from talent_scout.tools.adzuna import parse_row


def cached_rows(folder: Path, limit: int = 50) -> list[dict]:
    """Select deterministic unique postings without sending a jobs API request."""
    rows = {}
    for path in sorted([*folder.glob("*.json"), *folder.glob("adzuna/*.json")]):
        for raw in json.loads(path.read_text(encoding="utf8")).get("results", []):
            row = parse_row(raw)
            rows.setdefault(row["id"], row)
            if len(rows) >= limit:
                return list(rows.values())
    return list(rows.values())


def json_outcome(message: Any) -> str:
    """Measure JSON syntax only where the provider exposes the argument text."""
    if message.invalid_tool_calls:
        argument = message.invalid_tool_calls[0].get("args")
    elif message.tool_calls:
        return "valid"
    else:
        argument = message.content
    if not isinstance(argument, str):
        return "unobservable"
    try:
        json.loads(argument)
        return "valid"
    except json.JSONDecodeError:
        return "invalid"


def evaluate(node: str, provider: str, rows: list[dict], role: str) -> tuple[dict, dict]:
    """Retain raw parsing outcomes before retries could hide differences."""
    _, name, chat = next(p for p in candidates(node) if p[0] == provider)
    method = {"method": "function_calling"} if provider == "nvidia" else {}
    bound = chat.with_structured_output(BatchAnalysis, include_raw=True, **method)
    skills, counts = {}, Counter()
    with get_usage_metadata_callback() as usage:
        for offset in range(0, len(rows), 5):
            chunk = rows[offset : offset + 5]
            response = bound.invoke(
                [
                    ("system", "Return one extraction per id. Record explicit skills only."),
                    (
                        "human",
                        json.dumps(
                            {"batch_id": f"batch-{offset}", "scope": role, "postings": chunk}
                        ),
                    ),
                ]
            )
            counts[json_outcome(response["raw"])] += 1
            parsed = response["parsed"]
            if (
                not parsed
                or {r.id for r in parsed.results} != {r["id"] for r in chunk}
                or len(parsed.results) != len(chunk)
            ):
                counts["invalid_batch"] += 1
                continue
            skills.update(
                {r.id: sorted({skill_name(s) for s in r.canonical_skills}) for r in parsed.results}
            )
    observable = counts["valid"] + counts["invalid"]
    return skills, {
        "model": name,
        "syntax_counts": dict(counts),
        "invalid_json_rate": counts["invalid"] / observable if observable else None,
        "tokens": usage.usage_metadata,
    }


def main() -> None:
    """Report paired skill differences with actual token counts and syntax denominators."""
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["gemini", "groq", "nvidia"], required=True)
    parser.add_argument("--role", required=True)
    args = parser.parse_args()
    rows = cached_rows(ROOT / ".cache")
    if not rows:
        parser.exit(2, "No cached Adzuna postings. A completed live run is needed.\n")
    try:
        fast, a = evaluate("analyze_batch", args.provider, rows, args.role)
        strong, b = evaluate("write_brief", args.provider, rows, args.role)
    except Exception as exc:
        parser.exit(
            2,
            f"Extraction comparison incomplete ({type(exc).__name__}). Check provider configuration.\n",
        )
    common = sorted(fast.keys() & strong.keys())
    diffs = {
        key: {"fast": fast[key], "strong": strong[key]}
        for key in common
        if fast[key] != strong[key]
    }
    sys.stdout.write(
        json.dumps(
            {
                "postings": len(rows),
                "paired": len(common),
                "fast": a,
                "strong": b,
                "skill_differences": diffs,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
