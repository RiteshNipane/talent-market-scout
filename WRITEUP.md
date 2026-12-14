# Talent Market Scout: design and evaluation

## Architecture

Typed LangGraph state carries a hiring request, search plan, postings, fetch log and report. Intake and planning use structured model output. The fetch agent selects planned titles and pages through one `search_jobs` tool. It returns a compact summary to the model and keeps full posting rows in the tool artifact. Deduplication feeds named batches to parallel extractors. Python rejoins by posting ID and calculates counts, listed-pay bands, skill shares, recency and confidence. Sample JSON preserves minimal source postings, page IDs and a relevant-posting ledger for independent checks.

The current source scope is India: matching cache first, then Jooble, with Adzuna fallback. Clarification and plan review pause before search and resume on the same thread ID.

The hosted demo is public so reviewers can open it without a password. It has no login or per-user workspace isolation; all visitors share the hosted preference identity. Public traffic can consume the configured model and jobs-provider quotas, so the app is for demo use and should not receive confidential hiring details.

## Human review

Intake pauses when the role or location needs clarification. The user can also edit the plan before fetching. The CLI and Streamlit UI resume the same thread. After resume, an interrupted node starts from its first line; side effects therefore belong after the interrupt. The ambiguous India example resolves to AI/ML engineer in Mumbai.

## Observed failures and limits

The provider smoke run returned HTTP 400 (`OpenAIInvalidRequestError`) from NVIDIA on structured calls. Its captured output did not identify the rejected field. NVIDIA is excluded from the default Gemini-then-Groq chain and can be retested with `SCOUT_ENABLE_NVIDIA=1`.

The Bangalore sample used five live Jooble page requests, one per planned title. It returned 150 fetched rows, 103 unique IDs and 61 relevant analyzed postings. The Mumbai AI/ML sample returned 150 fetched rows, 123 unique IDs and 44 relevant postings. These funnels show title and relevance filtering, not measured precision; no independent relevance labels exist. The Texas sample was never completed as a live report and is outside the current India-only scope. Each archived sample has only two disclosed salaries, so its pay band is based on two observations.

## Next evaluation

Hand-check the IDs printed by `scripts/trace_numbers.py`, then label random postings for relevance, skills and pay units. Measure new relevant IDs from each widening. A hosted service also needs durable graph checkpoints, shared quota enforcement and fresh source-coverage checks.

## Claims to verify before presenting

- Check that source posting IDs support the displayed salaries and skill counts; recomputation does not verify the source's truth.
- Confirm the Jooble portal's current quota and India-key status before another live run.
- Treat the provider order and NVIDIA 400 as observations, not future guarantees.
- State each archived sample's date and two-posting pay denominator when quoting market figures.
