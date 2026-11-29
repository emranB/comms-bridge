#!/usr/bin/env bash
set -euo pipefail

if ! command -v uv >/dev/null 2>&1; then
    printf '%s\n' 'Install uv to run this bridge: https://docs.astral.sh/uv/getting-started/installation/' >&2
    exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
options=(--no-env-file)
if [[ -f "$script_dir/.env" ]]; then
    options=(--quiet --env-file "$script_dir/.env")
fi
exec uv run --locked "${options[@]}" --script "$script_dir/src/server.py" "$@"
