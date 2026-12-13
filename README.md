# Talent Market Scout

Scout turns a role and location into a hiring brief backed by individual job ads. It asks for missing scope, searches the configured source, extracts skills from posting snippets, and calculates every statistic in Python. Each insight reports its sample size, confidence and up to five posting IDs.

## Quickstart

Python 3.11+; verified locally with Python 3.12. From an empty directory in PowerShell, substitute the repository URL or path for `<repository>`.

```powershell
git clone <repository> .
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
Copy-Item .env.example .env
.\.venv\Scripts\python -m talent_scout --offline "Javascript Developer in Marlow"
```

On Linux or macOS use `.venv/bin/python` and `cp`. Offline mode uses a scripted model. A fresh checkout includes a historical Marlow example. Its source is [Adzuna's search documentation](https://developer.adzuna.com/docs/search).

With the original market caches present, run `python -m talent_scout --offline "Data Analyst, Bangalore"`. For `--offline "Engineer, Texas"`, answer the two prompts with **software engineer** and **Austin**. The replay selects the corresponding Adzuna page and reports the actual IDs, cache hits and local quota. Setting `OFFLINE=1` also enables replay for the CLI and UI. Offline skills use literal mentions from a small vocabulary and support rehearsing the graph.

For live evaluation, configure model and job source credentials locally. Gemini API access requires age 18 or above. The offline CLI needs no account. [Gemini terms](https://ai.google.dev/gemini-api/terms)

With the virtual environment active, the live entry point is `python -m talent_scout "Data Analyst, Bangalore"`. Reports are written to `runs/<thread_id>/`. The JSON export includes the per-posting evidence ledger and token usage. Markdown presents the hiring brief. The fetch log records queries and page outcomes.

## Job sources

The intake model reads the market from the initial request and passes its two-letter country code into the search plan. With `JOBS_SOURCE=auto`, India (`in`) uses the `JOOBLE_INDIA_API_KEY` endpoint, and the US (`us`) uses `JOOBLE_API_KEY`; the adapter uses Jooble first and falls back to Adzuna when Jooble is missing, unavailable or returns no jobs. Other countries use Adzuna directly. Set `JOBS_SOURCE=adzuna` to force Adzuna. Setting `JOBS_SOURCE=jooble` prefers Jooble for India and the US and still uses Adzuna outside those markets. Provider caches are separate, so existing Adzuna cached searches remain available. `OFFLINE=1` or `--offline` uses matching cached pages and local fixtures only. See the [Jooble REST API documentation](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation).

## Graph

Generated with `make graph`. The standalone diagram is [docs/graph.mmd](docs/graph.mmd).

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	intake(intake)
	plan_search(plan_search)
	analyze_batch(analyze_batch)
	write_brief(write_brief)
	fetch_agent(fetch_agent)
	fetch_tools(fetch_tools<hr/><small><em>__tools = search_jobs</em></small>)
	clarify(clarify)
	approve_plan(approve_plan)
	normalize_dedupe(normalize_dedupe)
	broaden_query(broaden_query)
	aggregate(aggregate)
	__end__([<p>__end__</p>]):::last
	__start__ --> intake;
	aggregate --> write_brief;
	analyze_batch --> aggregate;
	approve_plan --> fetch_agent;
	broaden_query --> fetch_agent;
	clarify --> intake;
	fetch_agent -.-> fetch_tools;
	fetch_agent -.-> normalize_dedupe;
	fetch_tools --> fetch_agent;
	intake -.-> clarify;
	intake -.-> plan_search;
	normalize_dedupe -.-> aggregate;
	normalize_dedupe -.-> analyze_batch;
	normalize_dedupe -.-> broaden_query;
	plan_search --> approve_plan;
	write_brief --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

A thread ID identifies one request. At a clarification or review pause, the checkpoint retains the graph state. Resume with the same graph instance, the same thread ID, and `Command(resume=...)`. The interrupted node starts again at its first line. Only its returned update appends answers. Restarting the process loses the in-memory checkpoints.

The model chooses a planned title and page via a bound tool. LangGraph injects the search scope. The tool returns a compact summary for the model and normalized rows in a message artifact. Up to six calls fit in one round. Each response page enters state once. The state reducer preserves the first row per source ID. Within an employer and location, the deduper also matches normalized titles and near-identical titles/snippets. This heuristic may merge distinct vacancies. Relevant titles contain the tokens of at least one planned variant.

A small sample triggers at most two widenings. The first relaxes title seniority, adds known synonyms and extends recency. The second expands radius and recency. The initial hiring scope still informs extraction. A source failure is recorded. The same bounded widening decision applies to empty and small results. After the budget is exhausted, the graph analyses whatever evidence was collected. Transport retry uses three attempts on 429, 5xx and transport errors. The disk cache uses query-only keys and a 12-hour lifetime.

## How the numbers are computed

| Indicator | Calculation and denominator |
|---|---|
| Demand | The denominator is all relevant, successfully analysed postings. Median age uses dated postings only; recent shares and employer concentration use all relevant postings. Anonymous employers remain in the denominator. |
| Pay disclosure | Count relevant ads whose source marks salary as listed. Predicted or missing pay is excluded. Disclosure rate divides that count by all relevant postings. |
| Annual salary band | Use the midpoint of listed bounds, or the sole valid bound. Convert hourly by 2,080, daily by 260, monthly by 12. If the period is unstated, magnitude bounds guard the annual assumption. Incompatible currencies and implausible amounts are excluded. From four observations apply 1.5 × IQR fences when IQR is positive, then linearly interpolate p25, median and p75. No qualifying observations means no band. |
| Skills | Extract explicit skills from truncated titles/snippets, canonicalize aliases, and count each skill once per posting. Divide by all relevant postings, including those with no identified skills. The appendix shows at most 15 skills and three example IDs each. |
| Evidence | Each insight has up to five supporting posting IDs. The JSON export includes a ledger of relevant posting dates, employers, distinct skills, salary bounds, extraction hints, exclusions and annual pay values. |

If a different reporting currency is requested, configured fixed FX multipliers are used and disclosed in the run assumptions. They are static assumptions, not live exchange rates.

## Confidence tags

Confidence is a reporting heuristic, not a probability. A dimension is Low when it has fewer than 10 supporting records or less than 30% coverage. It is Medium from 10 records with at least 30% coverage until the High requirements are met. High requires at least 30 supporting records, at least 60% coverage and a non-thin search. Thin data caps High at Medium; it does not raise a Low result. For pay, support is the number of listed salaries. Other dimensions use relevant postings and dimension-specific coverage, such as the share with dates or a named employer.

## Hiring outlook

The outlook is a deterministic demand-side proxy. “Hard to fill” is suggested when relevant volume is below the search target and either no skill appears in at least 30% of the sample or at least half of the analysed ads are senior or lead. “Favourable” requires volume at or above target, at least three known employers, less than 50% of postings among the top three employers, at least three broadly mentioned skills, and a non-thin sample. All other cases are “Competitive.” For a Competitive result, high 7-day recency combined with low pay disclosure adds that numeric rationale. Missing dates do not count as zero recency. The label measures advertised employer demand; it does not measure candidate supply or time to hire.

## Known limitations

- Descriptions are source snippets, so skills and seniority can be missed.
- Many postings omit pay; salary bands use only comparable, explicitly listed salaries.
- The outlook is a demand-side proxy with no candidate supply or time-to-hire data.
- Source coverage is market-specific. Jooble is configured for India and the US; Adzuna supplies other countries and acts as a fallback.
- Static FX assumptions can become stale and are shown in the run notes.
- Title similarity and fuzzy repost deduplication are heuristics; similar but distinct vacancies may be merged.


## Model configuration

For each configured provider, set a model ID per node in `.env`. The environment template uses Gemini 3.1 Flash-Lite for fast intake, tool use and extraction, and Gemini 3.5 Flash-Lite for brief writing. Both support structured outputs; Gemini 3.1 Flash-Lite also supports function calling and is aimed at high-frequency lightweight tasks. A 503 still means the service is temporarily overloaded, so a model swap cannot guarantee availability; retries and provider fallback remain important. Provider catalogues and account entitlements can change. Gemini is primary, then Groq, then NVIDIA. Only configured providers participate. NVIDIA uses its OpenAI-compatible chat completions endpoint. Each adapter binds its tools or Pydantic schema before LangChain chains the fallbacks.

| Setting | Effect |
|---|---|
| `GEMINI_API_KEY`, optional `GROQ_API_KEY` / `NVIDIA_API_KEY` | Credentials for configured providers. Each run records the serving provider and model per node. |
| `<PROVIDER>_<NODE>_MODEL` | Use the FAST tier for INTAKE, PLAN_SEARCH, FETCH_AGENT and ANALYZE_BATCH. WRITE_BRIEF selects STRONG. Change one entry to switch one node. |
| `JOBS_SOURCE` | `auto` uses Jooble for India and the US, with Adzuna fallback; other markets use Adzuna. `adzuna` forces Adzuna. `jooble` prefers Jooble for supported markets. |
| `JOOBLE_INDIA_API_KEY`, `JOOBLE_API_KEY` | Country-scoped Jooble credentials for India and the US. Keep each key in `.env`; the request URL contains the key and is never written to the audit log. |
| `OFFLINE` | Set to `1` to use local evidence, including expired matching cache pages. Live mode uses a 12-hour freshness limit. |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_CALL_LIMIT` | The shared SQLite counter limits attempts to five per rolling minute and at most 25 in total, including retries. Calls made elsewhere count separately on the provider dashboard. |
| `FX_<FROM>_<TO>` | Optional static multiplier for an explicitly requested currency. Missing rates keep the native currency and add a run note. |
| `SCOUT_UI_PASSWORD` | Optional password for a local UI. Set SCOUT_HOSTED=1 and configure a password on any hosted instance. With that flag, the UI refuses to run without a password. |
| `config.py` | Request budgets, cache lifetime, extraction concurrency, confidence cutoffs and model request limits. The local provider ceilings are conservative choices. Account quotas may differ. |

Malformed structured output gets one correction with validation feedback per provider. A failed writer falls back to computed wording. The numeric guard compares each field with its evidence; semantic rewording still benefits from human review. Thin data caps confidence. Descriptions are truncated, each run covers one country, and a sample of job ads provides a demand-side proxy with no supply data. Adzuna documents 25 evaluation calls. [Evaluation allowance](https://developer.adzuna.com/signup/success) · [Query parameters](https://developer.adzuna.com/swagger/spec/test2.json)

The example Groq models are GPT OSS 20B and 120B. NVIDIA's examples are Nemotron 3.5 Bolt and Super. These are catalogue choices; live compatibility still needs the per-provider smoke check. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [NVIDIA Bolt](https://build.nvidia.com/nvidia/nemotron-3.5-bolt-e4b) · [NVIDIA Super](https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b)

## Commands

| Command | Result |
|---|---|
| `make check` or `python scripts/check_secrets.py` | Check the Git index and tracked and non-ignored working files for configured job and model provider credentials. |
| `make setup`, `make test`, `make run REQUEST="Data analyst, Bangalore"` | Editable install, offline pytest suite, live CLI. |
| `python -m streamlit run app/streamlit_app.py` | Streamed node progress, clarification and plan approval. |
| `make samples` | Export the two live Jooble-backed examples after configuring the model and country-specific Jooble keys. |
| `python -m scripts.smoke_test_models` | Separate per-provider checks for typed intake, tool use and five posting extractions. Missing providers are labelled SKIP. |
| `python -m scripts.compare_extraction --provider gemini --role "Data analyst"` | FAST vs STRONG on up to 50 identical cached postings, paired skill differences, token totals, syntax error rate and schema failures. Requires eligible live access. |
| `python -m ruff check .` and `python -m black --check .` | Lint and formatting checks. |

See [the design write-up](WRITEUP.md) and [the interview demo](DEMO_SCRIPT.md).

## Verification record

On this Windows workspace with Python 3.12.10, the offline suite passed 98 tests, Ruff passed, Black passed for each changed Python file, and the secret scan passed. The tests use mocked HTTP responses; no live model or jobs API calls were made.

## Assessment evidence

| Area | Points | Where to verify |
|---|---:|---|
| Graph and state | 25 | `graph.py`, `state.py` and `routing.py` define the typed channels, conditional edges and Send fan-out. `test_analysis.py` exercises the analysis cap; `test_batch_contract.py` covers 450 records and a failed batch. |
| Human review and robustness | 20 | `test_graph.py` resumes on the original thread. `test_delivery.py` covers UI pauses, exhausted quota and provider outage. |
| Output quality | 20 | `nodes/aggregate.py` and the exported ledger expose pay exclusions, skill denominators, employer counts and recency. `test_market_stats.py` and `test_report_delivery.py` validate the facts and both offline end-to-end reports. Live examples remain pending source readiness. |
| Prompting and schemas | 15 | `schemas.py`, `llm.py`, `nodes/analyze_batch.py`, `nodes/write_brief.py` and `validation.py` constrain structured output and recover from numeric errors. `test_batch_contract.py` exercises malformed output and fallback. |
| Code and README | 10 | The setup commands, pinned requirements and offline suite cover a fresh checkout. Public GitHub publication is pending. |
| Extras | 5 | The Streamlit review form, editable search plan, parallel analysis, token logs and evaluation allowance guard are implemented. |
| Write-up | 5 | [Design and failure observations](WRITEUP.md). Verify the pay disclosure fraction, top skill support and extra relevant IDs gained from each wider scope using your own live runs before citing them in an interview. |
| Live interview | — | [Timed walkthrough](DEMO_SCRIPT.md), per-node provider receipts and the offline clarification rehearsal. Validate the two real reports before presenting them. |
