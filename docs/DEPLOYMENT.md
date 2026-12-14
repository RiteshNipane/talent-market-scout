# Deployment

## Hosted web app

`api/main.py` serves the minimal UI in `frontend/`. The Streamlit app remains available for local use. In Vercel, configure `SCOUT_UI_PASSWORD`, `SCOUT_STORE_DSN`, `SCOUT_HOSTED=1`, and at least one supported model key and jobs-source key. Never deploy `.env`. Vercel's filesystem is ephemeral, so hosted file caches use `/tmp`; LangGraph preferences and pause checkpoints require PostgreSQL.

## Intake behavior

Hiring requests are plain text. The graph uses its server-side intake model by default. Set `BROWSER_INTAKE=1` to opt into WebLLM with the Qwen3 1.7B quantized model. On first use, the browser downloads the model files and caches them locally. Browser intake needs WebGPU and runs on HTTPS or localhost. The UI displays a notice if model loading or inference fails, then sends the original plain-text request or clarification answers to the configured server model provider.

Regardless of which intake parser runs, server-side deterministic ambiguity checks run on the final parsed request before the graph can search. Search planning, posting analysis and brief writing use the configured hosted model providers, and job search contacts the configured jobs source.

Build the static browser worker bundle before deploying or serving the hosted UI:

```powershell
npm ci
npm run build:local-intake
```

The bundle is written to `frontend/assets/` and served with the rest of the frontend.
