PYTHON ?= python
.PHONY: setup test run samples graph
setup:
	$(PYTHON) -m pip install -e .
test:
	$(PYTHON) -m pytest -q
run:
	$(PYTHON) -m talent_scout "$(REQUEST)"
samples:
	$(PYTHON) -m scripts.run_sample clear_data-analyst-bangalore
	$(PYTHON) -m scripts.run_sample ambiguous_engineer-texas
graph:
	$(PYTHON) -m scripts.export_graph
