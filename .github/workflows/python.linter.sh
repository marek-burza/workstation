#!/usr/bin/env sh

set -e

unset VIRTUAL_ENV
uv venv --allow-existing
uv pip install -r .github/workflows/requirements.txt --torch-backend cpu
echo "--- ruff ---"
uv run --no-project ruff check --config .github/linters/.ruff.toml roles/tools/files pdfs
uv run --no-project ruff format --check --diff --config .github/linters/.ruff.toml roles/tools/files pdfs
echo "--- ty ---"
uv run --no-project ty check roles/tools/files pdfs
echo "--- mypy ---"
uv run --no-project mypy roles/tools/files pdfs
echo "--- bandit ---"
uv run --no-project bandit --skip B101 -r roles/tools/files pdfs
echo "--- complexipy ---"
uv run --no-project complexipy roles/tools/files pdfs --max-complexity-allowed 25
