# Interview walkthrough · 2 minutes 45 seconds

| Time | Show | Say or do |
|---|---|---|
| 0:00–0:20 | README graph | Start at intake and point to the two conditional decisions. Show where a thin search can loop twice. |
| 0:20–0:40 | talent_scout/state.py | Trace a posting through the ID reducer. Show why parallel batch results append and why scalar fields replace. |
| 0:40–1:00 | nodes/clarify.py and cli.py | Show interrupt, the thread ID, and Command(resume=...). The node replays from its first line, so the answer is appended after the pause returns. |
| 1:00–1:20 | graph.py and tools/adzuna.py | Show bind_tools on each provider in llm.py and ToolNode in graph.py. The model selects a page. Counts return in content and posting records travel in the artifact. |
| 1:20–1:40 | evidence.py and compensation.py | Pick a named skill and show how aliases collapse within a posting. Trace a salary from bounds through annualization into the sample median. |
| 1:40–2:25 | CLI | Run `python -m talent_scout "Engineer in Texas"`. Clarify “Software engineer in Austin.” Follow the node names and open the JSON evidence ledger. If the network is slow, show a previously completed real sample and identify it as saved output. |
| 2:25–2:45 | Run notes | Report the actual denominator and pay disclosure. Explain why snippets miss skills and why the outlook measures employer demand. If quota is exhausted, show the recorded failure and explain why a salary band can be absent. |

Before the interview, run the exact request with your configured keys, note the cache expiry and inspect one posting behind each insight. Use `python -m pytest -s tests/test_analysis.py -k malformed_writer` to demonstrate the controlled output failure offline.
