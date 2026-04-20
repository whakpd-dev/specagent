.PHONY: install dev demo demo-devops test lint build-from-spec doctor clean

install:
	python -m pip install -e .

dev:
	python -m pip install -e ".[dev]"

doctor:
	specagent doctor

demo:
	specagent run "create a FastAPI hello app with a /health endpoint and a pytest smoke test" \
		--workdir ./artifacts/demo1 --yes

demo-devops:
	specagent run "write a bash script that sets up a python venv, installs ruff, runs it, and prints a summary; make it idempotent" \
		--workdir ./artifacts/demo2 --yes

test:
	pytest -q

lint:
	ruff check src tests

build-from-spec:
	bash scripts/build_from_spec.sh

clean:
	rm -rf artifacts .pytest_cache .ruff_cache build dist *.egg-info
	find . -name __pycache__ -type d -exec rm -rf {} +
