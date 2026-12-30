#!/bin/sh
set -e
echo "--"
echo "-- UV"
echo "--"

"$HOME/.local/bin/uv" self update ||
	curl -fsSL https://astral.sh/uv/install.sh | sh
