https://github.com/user-attachments/assets/f3fd6ee6-8612-42f6-8ba4-ec9f7efde482

# Talent Market Scout

**Live app:** [Talent Market Scout](https://talent-market-scout-iota.vercel.app/)

**Walkthrough video (first 3 minutes, captions included):** [Watch or download](docs/videos/talent-market-scout-walkthrough-3min.mp4)

![Talent Market Scout LangGraph state graph](docs/stategraph.png)

Talent Market Scout turns a hiring request into an evidence-backed view of advertised job demand. It clarifies the role and geography, proposes a bounded search plan, waits for approval in interactive UIs, fetches and deduplicates job postings, analyzes evidence in parallel, computes market statistics in Python, and produces a report with traceable posting IDs.

The project includes a CLI, a local Streamlit interface, and a public FastAPI web UI for Vercel. Anyone can start a hosted search, so live usage is subject to provider quotas. Hosted sessions are anonymous; do not submit confidential hiring details. Requests are plain text; PDF upload and extraction are not part of the current app.

## Quick start

In PowerShell, replace `<repository>` with the Git URL or local clone source:

```powershell
git clone <repository> .
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m talent_scout --offline "Data Analyst, Bangalore"
```

The offline command uses a local fixture or matching cached postings with a scripted model. It does not call model or job-search APIs. On macOS/Linux, use `.venv/bin/python` and `cp .env.example .env`.

For live runs, add `GEMINI_API_KEY` and `JOOBLE_INDIA_API_KEY` to `.env`. `GROQ_API_KEY` enables a model fallback; `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` enable the secondary job source. Never commit `.env` or share the local `.cache` directory.

```powershell
.\.venv\Scripts\python.exe -m talent_scout "Data analyst in Bangalore, India"
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

The CLI writes `brief.md`, `brief.json`, and `run_log.md` under `runs/<run_id>/`. Add `--offline` to replay local evidence, `--dev` to limit analysis to 60 postings, or `--no-cache` to bypass the model-response cache. The settings and credentials are listed in [`.env.example`](.env.example).

## Features

| Area | What the app does |
|---|---|
| Intake | Parses a role, location, seniority, work mode, and currency. A specific role in a recognized Indian city can use a deterministic fast path; other requests use the configured server model by default. |
| Clarification | Runs server-side scope checks after every parser, including optional browser intake. It asks targeted follow-up questions for broad roles or unclear/unsupported locations, with at most two clarification rounds. |
| Search planning | Suggests up to five related titles and a date window, radius, target, and minimum evidence count. The web and Streamlit UIs pause so the user can edit and approve the plan before search. The CLI continues without this approval pause by default. |
| Job data | Routes India searches to Jooble, with Adzuna fallback. Routes supported non-India country requests directly to Adzuna using that country's endpoint. Source-specific page caches preserve existing Adzuna cache entries. |
| Evidence analysis | Deduplicates source-prefixed posting IDs, filters likely title matches, extracts relevant skills, seniority, work mode, and explicitly listed salary details, then computes statistics in Python. |
| Parallel graph work | Uses LangGraph `Send` to analyze batches of up to 40 postings in parallel, then rejoins results before calculating the report. |
| Resilience | Retries temporary provider throttling, asks once for corrected structured output, then tries the next configured model provider. A deterministic report is available if the brief-writing model fails. |
| Reports and audit | Produces a Markdown brief and JSON data with evidence IDs, run assumptions, source attempts, cache activity, and per-node model/token usage. |
| Long-term preference | LangGraph Store remembers a user's report currency across runs. Local runs use SQLite; hosted runs use PostgreSQL. |
| Interfaces | The CLI and Streamlit app are available locally. The public hosted web UI has a dark default theme, a short animated loading mark, a fixed request panel, a scrollable report panel, live progress, clarification, plan approval, and report downloads. Anyone can start a live run, subject to provider quotas. Hosted setup is in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). |
| Optional local intake | `BROWSER_INTAKE=1` enables WebLLM for browser-side parsing in a supported browser. The rest of the workflow still uses configured server models and job APIs. On browser model or inference failure, the UI shows a notice and falls back to server intake. |

### Workflow

```mermaid
flowchart TD
    A[Plain-text hiring request] --> B{Intake path}
    B -->|Specific role + recognized India city| C[Deterministic intake rules]
    B -->|Default| D[Server-side intake model]
    B -->|Opt-in hosted browser intake| E[WebLLM in browser]
    E -->|Load or inference failure| D
    C --> F[Server-side ambiguity and country guards]
    D --> F
    E --> F
    F -->|Needs details| G[Clarification interrupt]
    G --> B
    F -->|Ready| H[Create search plan]
    H --> I{Plan approval enabled?}
    I -->|Interactive UI| J[User edits or approves]
    I -->|CLI default| K[Continue with proposed plan]
    J --> L[Fetch agent]
    K --> L
    L --> M[search_jobs tool]
    M -->|More bounded page calls| L
    L --> N[Normalize, deduplicate, and title-check]
    N -->|Below minimum and retries remain| O[Widen search]
    O --> L
    N -->|No postings or token guard reached| P[Aggregate available evidence]
    N -->|Evidence ready| Q[Cap and split into batches of 40]
    Q --> R[Parallel analyze_batch workers via Send]
    R --> P
    P --> S[Compute metrics and evidence ledger]
    S --> T[Write validated brief or deterministic fallback]
    T --> U[Markdown, JSON, and run log]
```

The compiled graph and generated image show the LangGraph node topology. The approval node is in the graph but only pauses when the caller enables approval; the hosted and Streamlit UIs do this, while the CLI does not by default. A run uses a thread ID so the graph can resume after clarification or plan approval. The graph's typed `ScoutState` carries parsed scope, questions and answers, the current plan, fetched postings, audit records, analyses, market statistics, report, and model usage receipts.

The fetch agent can make bounded calls to the single `search_jobs` tool. The tool gives the model a short summary and keeps full postings in its artifact for the graph. Search widening is limited to two rounds. Once results are deduplicated and title-checked, the graph dispatches up to 500 postings in batches of 40, with at most three model calls running concurrently. Aggregation rejoins analyses by posting ID.

### Web and local intake behavior

Server-side intake is the default. `BROWSER_INTAKE=1` is an opt-in for the hosted browser UI: WebLLM downloads and caches the Qwen3 1.7B quantized model in the browser and requires WebGPU plus HTTPS or localhost. If it cannot load or return a valid parse, the UI reports the fallback and sends the original request or clarification answers to server intake. Regardless of parser, deterministic server-side ambiguity and country checks run before a job search. Browser-local intake only replaces the intake parse; it does not make planning, search, analysis, or report writing local.

India uses Jooble; supported Adzuna country markets are searched through Adzuna. An unsupported country is clarified or stopped before a job source is called. The request accepts plain text only; PDF extraction is not implemented. Hosted request text is limited to 20,000 characters.

## Job-source routing and limits

`JOBS_SOURCE=auto` checks a matching source-specific page cache first. For India it searches Jooble, falling back to Adzuna when Jooble fails or returns no jobs. For other supported country codes it goes directly to Adzuna and uses that code in Adzuna's country-specific endpoint. `JOBS_SOURCE=jooble` still routes non-India markets to Adzuna because the configured Jooble credential is India-scoped. `JOBS_SOURCE=adzuna` selects Adzuna for all supported markets. The [Adzuna search endpoint](https://developer.adzuna.com/docs/search) uses the country in `jobs/{country}/search/{page}`.

Supported Adzuna country codes and native currencies are: `us` USD, `gb` GBP, `au` AUD, `ca` CAD, `de`/`fr`/`nl`/`be`/`at`/`it`/`es` EUR, `ch` CHF, `pl` PLN, `sg` SGD, `nz` NZD, `za` ZAR, `br` BRL, and `mx` MXN. India (`in`, INR) remains on Jooble in `auto` mode. Other country codes are rejected before an API call.

| Setting | Purpose |
|---|---|
| `JOOBLE_INDIA_API_KEY` | India-scoped Jooble credential. |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Optional Adzuna fallback credentials. |
| `JOBS_SOURCE` | `auto`, `jooble`, or `adzuna`; defaults to `auto`. |
| `OFFLINE=1` or `--offline` | Prevents live model and jobs API requests; uses local fixtures and cache pages. Offline replay may use old cached postings. |
| `ADZUNA_CALL_LIMIT` | Local Adzuna evaluation ceiling, up to 25 calls. Retries count against it. |
| `ADZUNA_PER_MINUTE` | Local ceiling of five Adzuna HTTP attempts per rolling minute. |
| `MAX_LIVE_CALLS_PER_RUN` | Up to ten HTTP attempts per source and graph thread, including retries. |

The Jooble request quota and portal rules can change; check the [Jooble REST API documentation](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation) and your portal before live runs. Jooble keys are country-scoped. The Adzuna evaluation counter is local to this workspace and does not include calls made elsewhere. Each fetch attempt is sanitized and recorded with source, outcome, status, result count, fallback reason, and duration; keys and credential-bearing URLs are removed from the audit output.

## Keeping model usage low

Defaults reduce repeated work and bound each run. These tradeoffs affect freshness and coverage, so the report includes counts and run notes where applicable.

| Saving | Default behavior | Tradeoff and refresh behavior |
|---|---|---|
| Model-response cache | `LLM_CACHE=1`; SQLite at `.cache/llm_responses.sqlite3`. Keys include node, provider, model name, prompt version, and exact normalized input. Only successful outputs are saved. | There is no time-to-live. Results stay until the database is removed. A provider can change behavior behind the same model name and still return the old cached answer. `LLM_CACHE=0` or CLI `--no-cache` bypasses reads and writes; increment the node's prompt version to make a new key. |
| Posting-analysis cache | `ANALYSIS_CACHE=1`; SQLite at `.cache/posting_analyses.sqlite3`. Keys include posting ID, normalized target role, and analysis prompt version. | There is no time-to-live and the posting text is not part of the key. If a job changes but keeps its ID, saved extracted facts can be stale. Set `ANALYSIS_CACHE=0` to re-analyze; changing this flag does not clear old records. |
| Job-page cache | Matching source/country/query pages are reused before live calls. Live pages default to a 12-hour freshness window (`CACHE_HOURS`). | Normal live mode refreshes expired pages. Offline mode can replay old pages without expiry, so offline results are historical evidence, not current openings. |
| Deterministic intake fast path | A specific role plus a recognized Indian city skips the intake LLM call. Broad titles such as "engineer" still use model intake and clarification guards. | Only a small set of literal role/city patterns qualify; this is a conservative shortcut and not a general natural-language parser. |
| Snippet trimming | Only the first `SNIPPET_MAX_CHARS=500` description characters are sent for each posting analysis. | Skills or terms appearing later in a long description can be missed. Set a larger value if more context is worth the extra tokens. |
| Cheap title filter | `ANALYZE_ONLY_TITLE_MATCHES=1` excludes titles that do not contain the planned title tokens before model analysis. | Unusual, abbreviated, or adjacent-role titles can be missed. Set it to `0` to disable this filter. |
| Posting caps and batching | `MAX_ANALYSED_POSTINGS=500`; `--dev` applies a 60-posting cap. Batches contain 40 rows; three workers can run concurrently. | Rows beyond the cap are not analyzed. The brief records capped/unanalysed counts. The cap may produce a thinner sample than the job source returned. |
| Model tiers and output limits | Intake, planning, fetch tool use, and posting analysis use the smaller per-node model tier; the brief writer uses the configured writer tier. Every node has a maximum output-token setting. | The writer uses a larger/newer model where configured because it must turn measured results into a coherent report. If model limits are reached, the deterministic report fallback preserves the computed statistics. |
| Soft run token budget | `MAX_TOKENS_PER_RUN=0` disables the guard. A positive value prevents later analysis fan-out once recorded usage reaches the limit and marks the report thin. | It is a soft limit: batches already dispatched may finish after the threshold is crossed. |
| Run usage audit | Every `run_log.md` and CLI summary shows per-node/provider calls, input/output tokens, and cache hits. | Cache hits show zero new model tokens. Job API usage is recorded separately in the fetch log. |

The model-response and posting-analysis caches have no age-based cleanup. For a fully fresh re-analysis, set both `LLM_CACHE=0` and `ANALYSIS_CACHE=0` for the run. `--no-cache` only disables the model-response cache; it does not disable posting-analysis reuse. Cache files can contain prompts, model responses, or posting-derived facts, so keep `.cache` private. Hosted cache files may be instance-local and ephemeral; see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## What the report measures

The report includes a short summary, four to six supported observations, confidence labels, evidence posting IDs, salary and skills recommendations when available, a demand-side outlook, run notes, and a skills evidence appendix. The JSON also contains market statistics and a per-posting evidence ledger. Reports use Python calculations for the numeric claims; the writer cannot invent or change a number without failing validation.

| Metric | Method |
|---|---|
| Counts and relevance | Raw fetched counts include page overlap. Unique rows use source-prefixed posting IDs and conservative fuzzy duplicate checks within known employer/location groups. Relevance requires title matching and a successful analysis. |
| Listed pay | Only clearly disclosed pay contributes; predicted or missing salary is excluded. Salary periods are normalized to annual equivalents using 2,080 hours, 260 workdays, or 12 months. Unsupported periods, incompatible currencies, and implausible values are excluded. |
| Salary band | Uses annualized, comparable listed salaries. With at least four usable salaries and a positive interquartile range, values beyond 1.5 x IQR are omitted. Quartiles use linear interpolation. |
| Currency | A saved preference can select INR, USD, GBP, or EUR for reports. Conversions use fixed illustrative rates in `talent_scout/config.py`, not live foreign-exchange rates. Other currencies are reported natively when no conversion rate is configured. |
| Skills | Explicit skills from analyzed titles/snippets are canonicalized and counted once per relevant posting. Shares use all relevant postings as the denominator. The appendix lists up to 15 skills. Lead skills are recommended only at `MIN_SKILL_POSTINGS=3` mentions or `MIN_SKILL_SHARE=0.10` of relevant postings; otherwise the report says there is not enough evidence. |
| Salary recommendation | Alongside any salary band, the report shows the number of postings with disclosed pay and a confidence tag from the existing sample-size and coverage rule. This describes evidence strength, not salary accuracy. |
| Recency and employers | Recency uses source dates among relevant postings. Employer concentration uses all relevant postings in its denominator; anonymous employers remain in the denominator. |
| Confidence | A reporting heuristic uses sample size, evidence coverage, and thin-data status. Low: fewer than 10 supporting rows or less than 30% coverage. High: at least 30 rows, at least 60% coverage, and non-thin data. Thin data caps confidence at Medium. |
| Hiring outlook | A deterministic demand-side heuristic scores six measured market signals against fixed thresholds below. It does not use the search target and is not a forecast of candidate supply or time-to-hire. |

### Hiring outlook rule table

The outlook counts one signal for each threshold crossed. A top-three employer share at or below the cutoff means listings are spread across many employers. Skill breadth counts skills each seen in at least 30% of relevant postings.

| Signal | Elevated when |
|---|---|
| Relevant volume | At least 100 relevant postings. |
| Employer breadth and concentration | At least 10 employers and the top three account for at most 50% of relevant postings. |
| Recency | At least 50% of relevant postings appeared within 7 days. |
| Pay disclosure | At least 30% of relevant postings list pay. |
| Skill breadth | At least 3 skills each appear in at least 30% of relevant postings. |
| Seniority mix | At least 50% of relevant postings are senior or lead roles. |

| Result | Rule |
|---|---|
| Hard to fill | 4 or more elevated signals. |
| Competitive | 2 or 3 elevated signals. If fewer than `OUTLOOK_MIN_RELEVANT=30` postings are available, this is the cautious default. |
| Favourable | 0 or 1 elevated signal. |

Below 30 relevant postings, the brief says the data is thin and marks outlook confidence Low, even if the available measurements cross several thresholds. Every reason cites the relevant posting count and the measured signals. The labels describe an advertised-demand proxy only.

`brief.json` contains the market-stat ledger and source posting evidence needed to audit counts. `scripts/trace_numbers.py` can recompute reported figures from saved sample reports; it does not rerun the model's relevance or extraction decisions.

## Caches and freshness at a glance

| Cache | Default expiry | What may go stale |
|---|---|---|
| Job search pages | 12 hours in live mode; offline mode can accept older pages | Job availability, listing details, salaries, and source dates. |
| LLM responses | No time-based expiry | Any cached node output if source text, model behavior, or business context changes without the cache key changing. |
| Posting analyses | No time-based expiry | Extracted relevance, skills, seniority, work mode, or pay if a listing changes under the same ID. |
| Currency preference | No time-based expiry | The last saved display-currency choice, until the user changes it or the store is cleared. |

Cache entries are local to the configured database/path. They are not shared automatically between developers, machines, or hosted instances. Prompt version changes invalidate LLM and analysis entries logically by using new keys, but do not remove old rows from disk.

## Models and reliability

Gemini is first in the default provider chain and Groq is the fallback. The defaults use `gemini-3.1-flash-lite` for intake, plan search, fetch-agent tool use, and posting analysis, and `gemini-3.5-flash-lite` for brief writing. Groq defaults use `openai/gpt-oss-20b` for the smaller nodes and `openai/gpt-oss-120b` for writing. Model names can be overridden per node in `.env`.

The writer tries NVIDIA NIM first when `NVIDIA_API_KEY` is configured, then falls back to Gemini and Groq. Its model can be set with `NVIDIA_WRITE_BRIEF_MODEL` (defaults to `nvidia/nemotron-3.5-super-vl-120b-a12b`); `GEMINI_WRITE_BRIEF_MODEL` and `GROQ_WRITE_BRIEF_MODEL` are optional overrides. NVIDIA remains opt-in for the other graph nodes via `SCOUT_ENABLE_NVIDIA=1`. Set the key and optional model in Vercel's environment settings as well as local `.env` when deploying. The hosted config endpoint and Vercel startup logs show missing environment variable names only. If a provider fails, the run log records its provider, model, error class, and a short sanitized reason.

Temporary model quota failures receive a bounded retry. Schema or domain validation failure gets one correction attempt, after which the next configured provider is tried. NVIDIA uses function calling for structured report output; if NIM fails, Gemini and Groq remain available as writer fallbacks. If every writer provider fails, the report uses a deterministic brief built from computed facts.

## Known limitations

- **Country coverage:** India uses the India-scoped Jooble key; international searches are limited to the configured Adzuna market codes listed above. Unsupported countries do not trigger a jobs search, and Adzuna credentials are required for international searches.
- **Text only:** there is no JD PDF upload, OCR, or document extraction path. Long web requests are capped at 20,000 characters.
- **Advertised demand only:** job-board listings are a sample of advertised employer demand, not the full labor market, candidate supply, or hiring time.
- **Snippet-based extraction:** salary, skills, seniority, and work mode can be missed when relevant details are absent from the provider snippet or lie beyond the configured snippet limit.
- **Search and dedupe heuristics:** title-token relevance can exclude unusual titles. Fuzzy duplicate checks can miss duplicates or merge near-identical postings from the same employer and location.
- **Sparse salary disclosure:** many postings omit pay; bands can be based on few or zero comparable salaries. Reported annualization and fixed currency rates are assumptions, not employer-confirmed total compensation or current FX quotes. The fixed conversion table does not cover every Adzuna market currency, so some preferred-currency requests fall back to native currency.
- **Cache freshness:** LLM and posting-analysis caches never expire automatically. Job-page cache data can also be old in offline mode. Disable caches or clear the relevant SQLite files when fresh evidence is required.
- **Hosted persistence:** Vercel's local filesystem is ephemeral. Durable user preferences and graph pauses require PostgreSQL. SQLite caches configured under `/tmp` may be instance-local and disappear when the instance is recycled.
- **Model/provider availability:** quotas, model names, output formats, and provider service behavior can change. Provider fallback helps with some failures but does not guarantee every run succeeds.

## Deployment and project guides

- [Deployment guide](docs/DEPLOYMENT.md): Vercel environment variables, public-access trade-offs, WebLLM build, PostgreSQL storage, and durable pause/resume.
- [Generated graph source](docs/graph.mmd): Mermaid source for the LangGraph node diagram shown above.
- [Design write-up](WRITEUP.md): architecture choices and observed failures.
- [Demo script](DEMO_SCRIPT.md): timed walkthrough.
- [`INTERVIEW_PREP.md`](INTERVIEW_PREP.md) is a local rehearsal checklist and is intentionally gitignored.

## Archived examples

The `samples/` directory contains sanitized Jooble runs captured on 13 December 2026: a Data Analyst search in Bangalore (150 fetched, 103 unique, 61 relevant, 2 disclosed salaries) and an AI/ML Engineer search in Mumbai (150 fetched, 123 unique, 44 relevant, 2 disclosed salaries). These are historical examples, not current openings. Their run logs include source attempts and model usage; use `scripts.trace_numbers` to audit saved figures against the recorded evidence.

## Commands and verification

```powershell
# Offline end-to-end replay
.\.venv\Scripts\python.exe -m talent_scout --offline "Data Analyst, Bangalore"

# Generate fresh live samples (check provider quotas first)
.\.venv\Scripts\python.exe -m scripts.run_sample clear_data-analyst-bangalore
.\.venv\Scripts\python.exe -m scripts.run_sample ambiguous_engineer-india

# Verify the offline suite and code style
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m black --check .
.\.venv\Scripts\python.exe scripts/check_secrets.py

# Regenerate or audit diagrams and report numbers
.\.venv\Scripts\python.exe -m scripts.export_graph
.\.venv\Scripts\python.exe -m scripts.trace_numbers samples/clear_data-analyst-bangalore/brief.json

# Optional live provider smoke test (makes model API calls)
.\.venv\Scripts\python.exe -m scripts.smoke_test_models
```

The test suite uses offline fixtures and mocked transports; it does not need live model or job API calls. On Linux/macOS, replace the Windows interpreter path with `.venv/bin/python`.
