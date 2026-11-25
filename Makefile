.PHONY: test lint build

test:
	uv run python -m unittest discover -s tests -v

# Shell templates live under src/coopedup/templates/ (from Phase 1 on).
lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src tests
	find src -name '*.sh' -print0 | xargs -0 -r shellcheck

build:
	uv build
