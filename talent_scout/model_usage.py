"""Summarize per-node provider calls, token use and cache hits."""

from collections import defaultdict

NODES = ("intake", "plan_search", "fetch_agent", "analyze_batch", "write_brief")


def token_total(receipts: list[dict]) -> int:
    """Sum token usage captured from successful model responses in this run."""
    return sum(
        int(call.get("input_tokens", 0)) + int(call.get("output_tokens", 0)) for call in receipts
    )


def usage_rows(receipts: list[dict]) -> list[dict]:
    """Group model receipts by node and serving provider/model."""
    grouped = defaultdict(
        lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_hits": 0}
    )
    for receipt in receipts:
        key = (
            receipt.get("node", "unknown"),
            receipt.get("provider", "unknown"),
            receipt.get("model", "unknown"),
        )
        row = grouped[key]
        row["calls"] += receipt.get("calls", 0 if receipt.get("cache_hit") else 1)
        row["input_tokens"] += receipt.get("input_tokens", 0)
        row["output_tokens"] += receipt.get("output_tokens", 0)
        row["cache_hits"] += receipt.get("cache_hits", int(receipt.get("cache_hit", False)))
        row["cache_hits"] += receipt.get("analysis_cache_hits", 0)
    return [
        {
            "node": node,
            "provider": provider,
            "model": model,
            **values,
        }
        for (node, provider, model), values in sorted(grouped.items())
    ]


def cache_hits_by_node(receipts: list[dict]) -> dict[str, int]:
    """Report even zero-hit nodes so each run has a complete cache audit line."""
    totals = {node: 0 for node in NODES}
    for row in usage_rows(receipts):
        totals[row["node"]] = totals.get(row["node"], 0) + row["cache_hits"]
    return totals


def format_token_usage_table(receipts: list[dict]) -> str:
    """Render the same compact usage table in CLI output and run logs."""
    header = "| Node | Provider / model | Calls | Input tokens | Output tokens | Cache hits |"
    divider = "|---|---|---:|---:|---:|---:|"
    rows = usage_rows(receipts)
    if not rows:
        rows = [
            {
                "node": "—",
                "provider": "—",
                "model": "—",
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_hits": 0,
            }
        ]
    lines = [header, divider]
    lines.extend(
        "| {node} | {provider} / {model} | {calls} | {input_tokens} | {output_tokens} | {cache_hits} |".format(
            **row
        )
        for row in rows
    )
    return "\n".join(lines)
