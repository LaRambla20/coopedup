.PHONY: test lint build

test:
	uv run python -m unittest discover -s tests -t . -v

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
