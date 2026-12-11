# Talent Market Scout

Give Scout a hiring request such as “Data analyst in Bangalore.” It asks for missing scope, searches Adzuna ads, and writes a market brief with a per-posting evidence ledger. Posting counts describe the returned sample. A vacancy can appear on other boards or under another title.

## Run locally

Use Python 3.12. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS/Linux activate with `source .venv/bin/activate` and use `cp .env.example .env`. Set the two Adzuna credentials and OpenAI project API key in your local `.env`. The offline suite runs immediately after installation without credentials.

```powershell
python -m pytest -q
python cli.py "Data analyst in Bangalore"
python -m streamlit run app/streamlit_app.py
```

The CLI writes `runs/<thread_id>/brief.json`, `brief.md`, and `run_log.md`. JSON includes the demand, pay, and skill calculations plus the evidence rows. The fetch log records queries, attempts, page sizes and cache hits. Streamlit shows progress and offers the brief in both formats after plan approval.

## Graph

OpenAI API calls use a project API key and separate API credits or billing. ChatGPT Plus covers usage in ChatGPT. Run the offline suite without either account. [Plus billing details](https://help.openai.com/en/articles/6950777-what-is-chatgpt-plus) · [Developer quickstart](https://developers.openai.com/api/docs/quickstart)

Exported with `build_graph(...).get_graph().draw_mermaid()`.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	intake(intake)
	clarify(clarify)
	plan_search(plan_search)
	approve_plan(approve_plan)
	fetch_agent(fetch_agent)
	fetch_tools(fetch_tools<hr/><small><em>__tools = search_jobs</em></small>)
	collect(collect)
	normalize_dedupe(normalize_dedupe)
	broaden_search(broaden_search)
	analyze_batch(analyze_batch)
	aggregate(aggregate)
	write_brief(write_brief)
	render(render)
	__end__([<p>__end__</p>]):::last
	__start__ --> intake;
	aggregate --> write_brief;
	analyze_batch --> aggregate;
	approve_plan --> fetch_agent;
	broaden_search --> fetch_agent;
	clarify --> intake;
	collect --> fetch_agent;
	fetch_agent -.-> fetch_tools;
	fetch_agent -.-> normalize_dedupe;
	fetch_tools --> collect;
	intake -.-> clarify;
	intake -.-> plan_search;
	normalize_dedupe -.-> aggregate;
	normalize_dedupe -.-> analyze_batch;
	normalize_dedupe -.-> broaden_search;
	plan_search -.-> approve_plan;
	plan_search -.-> fetch_agent;
	write_brief --> render;
	render --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

A thread ID identifies one request. At a clarification or review pause, the checkpoint retains the graph state. Resume with the same graph instance, the same thread ID, and `Command(resume=...)`. The interrupted node starts again at its first line. Only its returned update appends answers. Restarting the process loses the in-memory checkpoints.

The model chooses a planned title and page via a bound tool. LangGraph injects the search scope. The tool returns a compact summary for the model and normalized rows in a message artifact. Up to six calls fit in one round. Each response page enters state once. The state reducer preserves the first row per source ID. Within an employer and location, the deduper also matches normalized titles and near-identical titles/snippets. This heuristic may merge distinct vacancies. Relevant titles contain the tokens of at least one planned variant.

A small sample triggers at most two widenings. The first relaxes title seniority, adds known synonyms and extends recency. The second expands radius and recency. The initial hiring scope still informs extraction. After a source failure the graph analyses the available evidence. Transport retry uses three attempts on 429, 5xx and transport errors. The disk cache uses query-only keys and a 12-hour lifetime.

## Interpreting a brief

| Indicator | Calculation and denominator |
|---|---|
| Demand | Relevant, successfully analysed records. Median age uses valid dates. Recent shares and employer concentration use all analysed records. |
| Pay | A known non-predicted salary bound counts as a disclosure. Take the midpoint when both bounds exist. For unspecified periods assume annual only above 15,000 in local currency (150,000 INR). Lower ambiguous amounts, incompatible currencies and implausible hourly/monthly values are excluded. |
| Annual salary band | Multiply hourly by 2,080 or monthly by 12. From four observations onward apply 1.5 × IQR fences when IQR is positive. Use linear interpolation for p25, median, p75. The band is absent if no observations qualify. |
| Skills | Extract explicit skills from truncated titles/snippets, canonicalize aliases, then count each skill once per posting. Divide by all analysed relevant postings, including those with no identified skills. |
| Evidence | At most five example IDs per insight. The full ledger records source salary bounds, hints, per-posting annual values, dates, employer and distinct skills. |

Confidence is a reporting heuristic, not a probability. Below 10 supporting records assign Low because a few records can change the conclusion. From 10 to 29 assign Medium. At 30 or more, require at least 60% coverage for High and 30% for Medium. A thin sample caps the result at Medium. For a pay-band claim, only the comparable disclosed rows support it. The disclosure statistic separately includes disclosed rows excluded from the band.

The demand-side outlook uses a rule based on the sample. High volume relative to target, at least 50% of ads posted in the last week, less than 50% at one employer, 30% pay disclosure and at least three observed skills indicate “Hard to fill.” A sufficiently dated, non-thin sample of at least 30 with under 25% posted in a week indicates “Favourable.” Other cases use “Competitive,” including a low-evidence neutral default for zero data. There are no candidate supply or time-to-hire measurements. Review the rationale before acting on that label.

## Configuration and limits

`LLM_PROVIDER`, `LLM_MODEL_STRONG`, `LLM_MODEL_FAST` and optional `LLM_MODEL_FALLBACK` select the model tiers. The default OpenAI adapter is installed. Other providers require their LangChain adapter and credentials and must support tools and structured output. The fallback is used for the second writing attempt. Python fills evidence, pay, confidence and metadata after drafting. The validator compares numeric tokens within each corresponding field. Human review is still needed for the meaning of free prose.

A run covers one supported country. If a different currency is requested, set a positive static multiplier such as `FX_INR_USD` from your chosen source, expressed as destination units per source unit. The report records the assumed rate. Without a configured rate it keeps the native currency. Model labels and snippet omissions can affect coverage. Missing dates reduce measured recency. The first 500 title matches enter analysis in batches of 40 and the run notes record truncation. The sample is selective and changes as ads expire.

Adzuna's signup page lists 25 evaluation calls before activation. Higher-volume limits depend on the account. Check the dashboard before a live demo. Cached pages use no requests. Each live call can spend quota on transport retries. Only the listing search endpoint is used. [Account limits](https://developer.adzuna.com/signup/success) · [Search docs](https://developer.adzuna.com/docs/search) · [OpenAPI parameters](https://developer.adzuna.com/swagger/spec/test2.json)

## Reproduce the graded examples

Use an unpaid Adzuna evaluation account for this demo. Set `ADZUNA_CALL_LIMIT` (0–25) to your remaining free allowance before the first live run. The ledger in `.cache/evaluation.sqlite3` counts all outbound attempts across CLI and UI runs from this checkout, including retries. Preserve this file when clearing cached pages. Cache hits remain available when the allowance is exhausted. Check the account dashboard for calls made elsewhere. The LLM provider has separate pricing.

```powershell
python -m scripts.run_sample clear_data-analyst-bangalore
python -m scripts.run_sample ambiguous_engineer-texas
```

These commands require live provider credentials. The Texas run supplies the scripted clarification “Software engineer, in Austin, Texas, United States.” Generated files go under `samples/<case>/`. The runner rejects incomplete runs. The offline suite uses a subset of the first example in Adzuna’s search documentation and synthetic edge cases under `tests/`.

## Verification

```powershell
python -m pytest -q
python -m ruff check .
python -m black --check .
```

See [the design write-up](WRITEUP.md) and [the interview demo](DEMO_SCRIPT.md).

## Assessment evidence

| Area | Points | Where to verify |
|---|---:|---|
| Graph and state | 25 | `graph.py`, `state.py` and `routing.py` define the typed channels, conditional edges and Send fan-out. `test_analysis.py` exercises the 500-posting cap. |
| Human review and robustness | 20 | `test_graph.py` resumes on the original thread. `test_delivery.py` exercises both UI pauses, exhausted quota and provider outage. |
| Output quality | 20 | `nodes/aggregate.py` and the exported ledger expose pay exclusions, skill denominators, employer counts and recency. Two live examples remain to be verified with credentials. |
| Prompting and schemas | 15 | `schemas.py`, `llm.py` and `nodes/brief.py` constrain responses and recover from numeric errors. `test_openai_adapter.py` checks the actual SDK request and parsed response offline. |
| Code and README | 10 | The setup commands, pinned requirements and offline suite cover a fresh checkout. Public repository publication is pending. |
| Extras | 5 | The Streamlit review form, editable search plan, parallel analysis, token logs and evaluation allowance guard are implemented. |
| Write-up | 5 | [Design and failure observations](WRITEUP.md). Verify the pay disclosure fraction, top skill support and extra relevant IDs gained from each wider scope using your own live runs before citing them in an interview. |
