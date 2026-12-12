# Talent Market Scout

A hiring manager can use job advertisements to see which employers are recruiting, what skills appear in descriptions and how often employers disclose pay. The unit of observation here is one relevant advertisement. The data cannot establish candidate availability or the total number of vacancies.

### Architecture

A typed LangGraph state carries the hiring request, search scope, postings, audit trail and report. Structured model calls translate the request into a search plan and extract skills and pay hints from snippets. Each provider binds its own search tool before fallback. The successful provider and model are recorded for each node. The tool-using model selects a title and page. The tool returns counts and example titles in the conversation and keeps full records in an artifact. This allows a second tool call to use the previous result without repeating every description in the prompt.

Python merges IDs, filters near duplicates and computes each statistic. A conditional edge widens a thin search at most twice. Parallel workers receive batches of 40 records and the reducer appends their results. Aggregation re-joins by posting ID, so completion order cannot change the selection. The report includes a ledger so a reviewer can reproduce a pay band or skill share.

### Human review

If intake lacks a useful title or location, the graph checkpoints the request and presents up to three questions. The client resumes with the same thread ID. An interrupted node runs again from the top, so it appends answers only after the interrupt returns. A vague reply or two completed rounds ends clarification with an assumption. The UI also pauses before the first search so the hiring manager can edit its scope.

### Failures observed in offline runs

A simulated 429 exhausted the HTTP attempts. The graph recorded the error and produced a brief with no salary band. A writer supplied an incorrect count twice. The field-level numeric check rejected both drafts and the report used computed wording. A graph seeded with more than 500 title matches analysed only 500. These observations come from controlled runs. The proportion of predicted salaries, snippet coverage and effect of geographic widening still need measurement on the live examples.

### Next evaluation

Inspect the Bangalore and Texas evidence IDs against the fetched records. Hand-label a small set of titles and skills, compare model extractions with those labels and review pay exclusions independently. Measure how many new relevant records each widening contributes. A production service would also need durable checkpoints and quota enforcement across hosts.
