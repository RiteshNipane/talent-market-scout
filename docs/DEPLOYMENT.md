# Deployment

## Hosted web app

`api/main.py` serves the minimal public UI in `frontend/`. The Streamlit app remains available for local use. In Vercel, configure `SCOUT_STORE_DSN`, `SCOUT_HOSTED=1`, and at least one supported model key and jobs-source key. The hosted API has no password gate: anyone who can open the deployment can start runs, so provider quotas may be consumed by public traffic. There is no login or per-user workspace isolation; visitors share the configured `SCOUT_USER_ID` (default `web`) and its saved currency preference. Do not submit confidential hiring details. Never deploy `.env`. Vercel's filesystem is ephemeral: set `LLM_CACHE_PATH=/tmp/llm_responses.sqlite3` and `ANALYSIS_CACHE_PATH=/tmp/analysis_cache.sqlite3` for writable, instance-local caches. LangGraph preferences and pause checkpoints require PostgreSQL.

## Durable preferences and pauses

LangGraph Store keeps a user's report-currency preference across separate runs. Local runs use `.cache/scout_store.sqlite` (override with `SCOUT_STORE_PATH`); the hosted UI uses `SCOUT_USER_ID` (default `web`) and the CLI uses `cli`. Hosted runs must set `SCOUT_STORE_DSN` to PostgreSQL. That database also stores LangGraph checkpoints so clarification and plan approval can resume after a serverless function restarts. Hosted mode fails closed when durable storage is missing.

## Intake behavior

Hiring requests are plain text. The graph uses its server-side intake model by default. Set `BROWSER_INTAKE=1` to opt into WebLLM with the Qwen3 1.7B quantized model. On first use, the browser downloads the model files and caches them locally. Browser intake needs WebGPU and runs on HTTPS or localhost. The UI displays a notice if model loading or inference fails, then sends the original plain-text request or clarification answers to the configured server model provider.

Regardless of which intake parser runs, server-side deterministic ambiguity checks run on the final parsed request before the graph can search. Search planning, posting analysis and brief writing use the configured hosted model providers, and job search contacts the configured jobs source.

Build the static browser worker bundle before deploying or serving the hosted UI:

```powershell
npm ci
npm run build:local-intake
```

The bundle is written to `frontend/assets/` and served with the rest of the frontend.
