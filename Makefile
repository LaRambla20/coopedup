.PHONY: test test-integration test-browser golden lint build

test:
	uv run python -m unittest discover -s tests -t . -v

# Needs Docker: run it in your own terminal (takes a few minutes the first time)
test-integration:
	COOPEDUP_INTEGRATION=1 uv run python -m unittest discover -s tests/integration -t . -v

# Starts your Chromium, without a window, on temporary projects (no Docker)
test-browser:
	COOPEDUP_BROWSER=1 uv run python -m unittest discover -s tests/browser -t . -v

# Rewrite tests/golden/ from the current generator (then review the diff!)
golden:
	UPDATE_GOLDEN=1 uv run python -m unittest tests.test_generator

# Shell templates live under src/coopedup/templates/ (from Phase 1 on).
lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src tests
	find src -name '*.sh' -print0 | xargs -0 -r shellcheck

build:
	uv build
