#!/usr/bin/env sh

set -e

unset VIRTUAL_ENV
uv venv --allow-existing
uv pip install -r .github/workflows/requirements.txt --torch-backend cpu
echo "--- ruff ---"
uv run --no-project ruff check --config .github/linters/.ruff.toml host pdfs
uv run --no-project ruff format --check --diff --config .github/linters/.ruff.toml host pdfs
echo "--- ty ---"
uv run --no-project ty check host pdfs
echo "--- mypy ---"
uv run --no-project mypy host pdfs
echo "--- bandit ---"
uv run --no-project bandit --skip B101 -r host pdfs
echo "--- complexipy ---"
uv run --no-project complexipy host pdfs --max-complexity-allowed 25
