# Talent Market Scout

Scout turns a role and location into a hiring brief backed by individual job ads. It asks for missing scope, searches Adzuna, extracts skills from posting snippets, and calculates every statistic in Python. Each insight reports its sample size, confidence and up to five posting IDs.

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

For live evaluation, an eligible operator configures their own provider credentials and Adzuna evaluation keys locally. Gemini API access requires age 18 or above. The offline CLI needs no account. [Gemini terms](https://ai.google.dev/gemini-api/terms)

With the virtual environment active, the live entry point is `python -m talent_scout "Data Analyst, Bangalore"`. Reports are written to `runs/<thread_id>/`. The JSON export includes the per-posting evidence ledger and token usage. Markdown presents the hiring brief. The fetch log records queries and page outcomes.

## Job sources

The source migration is in progress. Adzuna serves the working search adapter. The proposed Jooble primary requires a sanitized, observed response before its parser is implemented. Its documented fields include a snippet, a salary string and an update timestamp. Coverage depends on the country of the issuing domain. Jooble documents 100 requests per key per UTC day. Live Jooble samples are pending. [Jooble REST API documentation](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation)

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

## Interpreting a brief

| Indicator | Calculation and denominator |
|---|---|
| Demand | Relevant, successfully analysed records. Median age uses valid dates. Recent shares and employer concentration use all analysed records. |
| Pay | A known non-predicted salary bound counts as a disclosure. Take the midpoint when both bounds exist. For unspecified periods assume annual only above 15,000 in local currency (150,000 INR). Lower ambiguous amounts, incompatible currencies and implausible hourly/monthly values are excluded. |
| Annual salary band | Multiply hourly by 2,080 or monthly by 12. From four observations onward apply 1.5 × IQR fences when IQR is positive. Use linear interpolation for p25, median, p75. The band is absent if no observations qualify. |
| Skills | Extract explicit skills from truncated titles/snippets, canonicalize aliases, then count each skill once per posting. Divide by all analysed relevant postings, including those with no identified skills. |
| Evidence | At most five example IDs per insight. The full ledger records source salary bounds, hints, per-posting annual values, dates, employer and distinct skills. |

Confidence is a reporting heuristic, not a probability. Below 10 supporting records assign Low because a few records can change the conclusion. From 10 to 29 assign Medium. At 30 or more, require at least 60% coverage for High and 30% for Medium. A thin sample caps the result at Medium. Pay insight support is the number of employer-disclosed salaries. The reported band uses the subset that can be compared after conversion and outlier handling.

The demand-side outlook uses a rule based on the sample. High volume relative to target, at least 50% of ads posted in the last week, less than 50% at one employer, 30% pay disclosure and at least three observed skills indicate “Hard to fill.” A sufficiently dated, non-thin sample of at least 30 with under 25% posted in a week indicates “Favourable.” Other cases use “Competitive,” including a low-evidence neutral default for zero data. There are no candidate supply or time-to-hire measurements. Review the rationale before acting on that label.


## Model configuration

For each configured provider, set a model ID per node in `.env`. The environment template has examples; provider catalogues and account entitlements can change. Gemini is primary, then Groq, then NVIDIA. Only configured providers participate. NVIDIA uses its OpenAI-compatible chat completions endpoint. Each adapter binds its tools or Pydantic schema before LangChain chains the fallbacks.

| Setting | Effect |
|---|---|
| `GEMINI_API_KEY`, optional `GROQ_API_KEY` / `NVIDIA_API_KEY` | Credentials for configured providers. Each run records the serving provider and model per node. |
| `<PROVIDER>_<NODE>_MODEL` | Use the FAST tier for INTAKE, PLAN_SEARCH, FETCH_AGENT and ANALYZE_BATCH. WRITE_BRIEF selects STRONG. Change one entry to switch one node. |
| `JOBS_SOURCE` | `auto` and `adzuna` currently read matching Adzuna cache entries before searching. An explicit `jooble` selection reports that verification is pending. |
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
| `make samples` | Requires a verified Jooble adapter. Export checks the source and live attempts before saving a sample. |
| `python -m scripts.smoke_test_models` | Separate per-provider checks for typed intake, tool use and five posting extractions. Missing providers are labelled SKIP. |
| `python -m scripts.compare_extraction --provider gemini --role "Data analyst"` | FAST vs STRONG on up to 50 identical cached postings, paired skill differences, token totals, syntax error rate and schema failures. Requires eligible live access. |
| `python -m ruff check .` and `python -m black --check .` | Lint and formatting checks. |

See [the design write-up](WRITEUP.md) and [the interview demo](DEMO_SCRIPT.md).

## Verification record

On Windows with Python 3.12, a fresh clone of revision `f95d8a1` installed with `pip install -e .`, completed the historical fixture CLI run, passed all 42 offline tests and reported no broken dependencies. The provider example updates were separately checked by binding all five nodes on all three adapters offline. Live model calls and sample-market measurements remain pending.

## Assessment evidence

| Area | Points | Where to verify |
|---|---:|---|
| Graph and state | 25 | `graph.py`, `state.py` and `routing.py` define the typed channels, conditional edges and Send fan-out. `test_analysis.py` exercises the 500-posting cap. |
| Human review and robustness | 20 | `test_graph.py` resumes on the original thread. `test_delivery.py` exercises both UI pauses, exhausted quota and provider outage. |
| Output quality | 20 | `nodes/aggregate.py` and the exported ledger expose pay exclusions, skill denominators, employer counts and recency. Two live examples remain to be verified with credentials. |
| Prompting and schemas | 15 | `schemas.py`, `llm.py` and `nodes/brief.py` constrain responses and recover from numeric errors. `test_openai_adapter.py` checks NVIDIA-compatible HTTP tool arguments offline. |
| Code and README | 10 | The setup commands, pinned requirements and offline suite cover a fresh checkout. Public GitHub publication is pending. |
| Extras | 5 | The Streamlit review form, editable search plan, parallel analysis, token logs and evaluation allowance guard are implemented. |
| Write-up | 5 | [Design and failure observations](WRITEUP.md). Verify the pay disclosure fraction, top skill support and extra relevant IDs gained from each wider scope using your own live runs before citing them in an interview. |
| Live interview | — | [Timed walkthrough](DEMO_SCRIPT.md), per-node provider receipts and the offline clarification rehearsal. Validate the two real reports before presenting them. |
