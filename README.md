# Talent Market Scout

![Talent Market Scout LangGraph state graph](docs/stategraph.png)

Talent Market Scout turns a role and location into an evidence-backed hiring brief. A typed LangGraph workflow clarifies the request, proposes a bounded search plan, fetches postings, deduplicates them, analyzes snippets, computes market numbers in Python, and writes a report. Each reported insight links back to posting IDs.

## Five-command setup

In PowerShell, replace `<repository>` with the Git URL or local clone source:

```powershell
git clone <repository> .
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m talent_scout --offline "Data Analyst, Bangalore"
```

That last command exercises the offline graph using local fixture/cache evidence; it does not need model or jobs credentials. On macOS/Linux, use `.venv/bin/python` and `cp .env.example .env`.

Run the offline checks with `\.venv\Scripts\python.exe -m pytest -q`, `\.venv\Scripts\python.exe -m ruff check .`, `\.venv\Scripts\python.exe -m black --check .`, and `\.venv\Scripts\python.exe scripts/check_secrets.py`. On Linux/macOS, replace the executable with `.venv/bin/python`.

## Run the CLI or UI

For live runs, set `GEMINI_API_KEY` and `JOOBLE_INDIA_API_KEY` in `.env`. Optional `GROQ_API_KEY` provides a model fallback; optional `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` provide a jobs fallback. The CLI writes JSON, Markdown and a fetch log under `runs/<thread_id>/`:

```powershell
.\.venv\Scripts\python.exe -m talent_scout "Data analyst in Bangalore, India"
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

Add `--offline` to the CLI, or set `OFFLINE=1`, to use matching disk-cache pages and local fixtures without remote calls. The UI reports node progress, presents clarification and plan-review forms, and offers report downloads. Hosted setup is documented in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Currency preference persists across local runs. Hosted storage, durable pauses and deployment settings are described in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Vercel web app

The separate `api/main.py` FastAPI entrypoint serves the minimal browser UI in `frontend/`; the Streamlit app remains available for local use. Deployment configuration and browser intake details are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Intake is plain text. The graph uses server-side intake by default; WebLLM is optional through `BROWSER_INTAKE=1` and falls back to server intake if browser inference fails. Server-side ambiguity checks always run before search.

### Keeping API usage low

The defaults avoid repeat model work and bound each run. Disable a cache or filter when debugging, and treat saved model outputs as snapshots of the prompt and source evidence that created them.

- **Model response cache:** `LLM_CACHE=1` saves successful outputs in `.cache/llm_responses.sqlite3`, keyed by node, provider, model, prompt version and input. Use `LLM_CACHE=0` or `--no-cache` to bypass it. A cached answer can become stale; bump the node version in `talent_scout/prompts.py` when its prompt contract changes.
- **Intake rules:** A specific role plus a known Indian city skips the intake model and logs `intake: rules`. Broad titles and unclear requests still use the model and log `intake: llm`; deterministic ambiguity guards run either way.
- **Posting analysis cache:** `ANALYSIS_CACHE=1` reuses validated facts by posting ID, target role and analysis prompt version. Set both `ANALYSIS_CACHE=0` and `LLM_CACHE=0` to force fresh analysis. Saved facts can age as listings change, so disable both when a fresh analysis is needed.
- **Shorter evidence:** `SNIPPET_MAX_CHARS=500` bounds each description sent for extraction. This reduces input tokens but can omit a useful detail that appears later in a long listing.
- **Title pre-filter:** `ANALYZE_ONLY_TITLE_MATCHES=1` sends only postings whose title contains the planned title tokens. This saves extraction calls; it can miss relevant jobs with unusual or abbreviated titles. Set it to `0` to disable.
- **Posting caps:** `MAX_ANALYSED_POSTINGS=500` caps normal runs; `--dev` caps a demo at 60. Batches stay at 40 postings, and each node has a configured output-token limit. The report records how many rows were capped or left unanalysed.
- **Model tiers:** Intake, planning, fetching and extraction use the smaller configured models. The stronger model is reserved for the final brief, where it turns measured evidence into readable recommendations.
- **Soft token budget:** `MAX_TOKENS_PER_RUN=0` leaves the guard off. A positive limit stops later fan-out once observed usage reaches the limit, marks the brief as thin and skips the writer call. Already dispatched parallel batches can finish after the limit is crossed.
- **Usage audit:** Every `run_log.md` and CLI summary includes calls, input/output tokens, cache hits and provider/model grouped by node. `run_notes` also reports cache hits for each node.

## Graph and state

The diagram is generated by `\.venv\Scripts\python.exe -m scripts.export_graph` and saved in [docs/graph.mmd](docs/graph.mmd).

```mermaid
graph TD
    start([start]) --> intake
    intake -->|missing details| clarify
    clarify --> intake
    intake -->|ready| plan_search --> approve_plan
    approve_plan --> fetch_agent
    fetch_agent -. tool call .-> fetch_tools[search_jobs]
    fetch_tools --> fetch_agent
    fetch_agent --> normalize_dedupe
    normalize_dedupe -->|thin results| broaden_query --> fetch_agent
    normalize_dedupe -->|enough results| analyze_batch
    analyze_batch --> aggregate --> write_brief --> done([end])
```

The typed state carries the parsed request, search plan, postings, fetch log, extraction results and report. Clarification and plan review checkpoint the graph. The CLI and UI resume using the same thread ID. Programmatic callers use the same config when resuming:

```python
config = {"configurable": {"thread_id": "request-123"}}
paused = graph.invoke({"raw_request": "Engineer, India"}, config)
result = graph.invoke(Command(resume=["AI/ML engineer", "Mumbai"]), config)
```

An interrupted node starts again from its first line when resumed. Keep side effects after `interrupt()` so a retry does not repeat them. The model selects a planned title and page; the single `search_jobs` tool returns a compact message to the model and full posting rows in the tool artifact. Analysis workers process named batches in parallel, while aggregation rejoins by posting ID.

## Job-source routing and budgets

The current product is scoped to India. A request for another country asks for an Indian location and does not search until the request is in scope. `JOBS_SOURCE=auto` checks the matching disk cache first, then searches Jooble India; a failed or empty Jooble result falls back to Adzuna. `JOBS_SOURCE=adzuna` selects Adzuna for India. `JOBS_SOURCE=jooble` prefers Jooble and keeps Adzuna as fallback. Both adapters use source-specific cache keys, so existing Adzuna cache entries remain available. `OFFLINE=1` or `--offline` uses cache and fixtures only.

| Setting | Purpose |
|---|---|
| `JOOBLE_INDIA_API_KEY` | India-scoped Jooble credential. |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Optional Adzuna fallback credentials. |
| `JOBS_SOURCE` | `auto`, `jooble` or `adzuna`; defaults to `auto`. |
| `OFFLINE` | `1` disables remote model and job-source calls and enables local replay. |
| `ADZUNA_CALL_LIMIT` | Workspace Adzuna evaluation ceiling, from 0 to 25. Retries count as calls. |
| `MAX_LIVE_CALLS_PER_RUN` | Ten HTTP attempts per source and graph thread, including retries. |
| `ADZUNA_PER_MINUTE` | Five Adzuna HTTP attempts per rolling minute across this workspace. |

Bangalore used five Jooble calls because the approved search plan had five title variants and requested one page per variant. The ten-call per-run ceiling leaves room for retries and a source fallback. The Jooble documentation currently lists a free limit of 100 requests per key, per country, per day, resetting at midnight UTC; check the portal for changes and usage made elsewhere. Adzuna's 25-call counter is local to this workspace, so consult its dashboard for external usage. Jooble keys are country-scoped; use an India-issued key from the India portal. See [Jooble's REST API documentation](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation).

Each fetch attempt is recorded with source, credential label, outcome, HTTP status, result count, fallback reason and duration. Keys and full URLs are scrubbed before the audit log is persisted. Failed sample exports are labeled `INCOMPLETE` and retain sanitized attempt details.

## How the numbers are computed

| Metric | Method |
|---|---|
| Posting counts | Fetched rows include page overlap; unique counts use source-prefixed posting IDs. Relevant counts include only successfully analyzed postings that pass the title relevance check. |
| Pay disclosure | Count listings with a clearly listed salary. Divide by all relevant analyzed postings. Predicted or missing salaries are excluded. |
| Annual pay | Use the midpoint of stated bounds, or the single stated bound. Convert hourly by 2,080, daily by 260 and monthly by 12. Unclear units, currency mismatches and implausible values are excluded. Apply 1.5×IQR fences only when at least four usable salaries have a positive IQR. Quartiles use linear interpolation. |
| Skills | Extract explicit mentions from posting titles/snippets, canonicalize aliases and count each skill once per posting. Percentages use all relevant postings as the denominator, including postings with no detected skills. |
| Recency and employers | Median age uses dated relevant postings; employer concentration uses all relevant postings, including anonymous employers in the denominator. |

`market_stats.ledger` preserves relevant IDs, employers, dates, salary bounds, currency and period hints, annualized pay status, and distinct skills. Each sample `brief.json` also contains minimal `source_postings` (including the 160-character snippet prefix used by dedupe) and the fetched page ID lists. `\.venv\Scripts\python.exe -m scripts.trace_numbers samples/clear_data-analyst-bangalore/brief.json samples/ambiguous_engineer-india/brief.json` recomputes fetched, fuzzy-unique and title-match counts from those saved records, then verifies the analyzed/relevant ID lists, pay, disclosure and skills against the ledger. It prints supporting IDs and exits nonzero on a mismatch. It does not rerun the model's relevance or extraction decisions.

Confidence is a reporting heuristic. Low means fewer than 10 supporting records or under 30% coverage. High requires at least 30 records, 60% coverage and a non-thin search; otherwise a qualifying result is Medium. Thin data caps High at Medium. The hiring outlook is a deterministic demand-side proxy based on volume, employers, concentration, skill breadth and seniority. It does not measure candidate supply or time to hire.

## Models and known limitations

Gemini is first in the default chain, with Groq as fallback. Gemini defaults use Flash-Lite models for intake, search tool use and extraction; the brief writer uses Flash-Lite as well. A smoke run returned HTTP 400 (`OpenAIInvalidRequestError`) for NVIDIA's OpenAI-compatible endpoint on structured calls. The response body did not identify the rejected field, so NVIDIA is excluded from the default chain. Set `SCOUT_ENABLE_NVIDIA=1` to opt in when retesting; this does not guarantee compatibility.

Descriptions are snippets, so skill and seniority extraction can miss context. Many ads omit salary; the pay band may contain very few observations. Jooble can return loose or repeated matches; title checks and fuzzy deduplication are heuristics and may miss or merge postings. Coverage is currently India-only, and archived samples reflect the search run recorded in their logs rather than current openings. The outlook describes advertised employer demand, not the full labor market.

## Archived India examples

The `samples/` folder contains two live Jooble-sourced reports captured on 13 December 2026, with sanitized per-page fetch logs:

- Data analyst, Bangalore: 150 fetched, 103 unique, 61 relevant and 2 disclosed salaries.
- AI/ML engineer, Mumbai: 150 fetched, 123 unique, 44 relevant and 2 disclosed salaries.

These are dated examples, not fresh search results. Each sample's `run_log.md` shows the source, live-call count, cache hits and remaining local budget. Run `\.venv\Scripts\python.exe -m scripts.trace_numbers <path-to-brief.json>` to audit the reported values against its ledger.

## Assessment and commands

- `\.venv\Scripts\python.exe -m pytest -q` runs the offline suite; mocked transports prevent jobs or model API calls.
- `\.venv\Scripts\python.exe -m ruff check .` and `\.venv\Scripts\python.exe -m black --check .` check style.
- `\.venv\Scripts\python.exe scripts/check_secrets.py` scans staged and non-ignored files; add `--history` to scan commit patches too.
- `\.venv\Scripts\python.exe -m scripts.export_graph` regenerates the graph diagram.
- `\.venv\Scripts\python.exe -m scripts.run_sample clear_data-analyst-bangalore` and `\.venv\Scripts\python.exe -m scripts.run_sample ambiguous_engineer-india` generate new live samples; each uses five Jooble page calls. Check current quotas first.
- `\.venv\Scripts\python.exe -m scripts.smoke_test_models` checks configured model providers; NVIDIA is skipped unless explicitly enabled.

See [WRITEUP.md](WRITEUP.md) for the design and observed failures, and [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for a timed walkthrough. [INTERVIEW_PREP.md](INTERVIEW_PREP.md) is a local rehearsal checklist and is intentionally gitignored.
