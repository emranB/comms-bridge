#!/usr/bin/env bash
set -euo pipefail

if [[ "${OS:-}" == Windows_NT ]]; then
    bridge_home="$(cygpath -u "${COMMS_BRIDGE_HOME:-$LOCALAPPDATA/Comms Bridge}")"
    uv="$bridge_home/bin/uv.exe"
else
    bridge_home="${COMMS_BRIDGE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/Comms Bridge}"
    uv="$bridge_home/bin/uv"
fi
if [[ ! -x "$uv" ]]; then
    uv="$(command -v uv || true)"
fi
if [[ -z "$uv" ]]; then
    printf '%s\n' 'Run ./scripts/install.sh on Ubuntu or scripts\install.bat on Windows first.' >&2
    exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
options=(--no-env-file)
if [[ -f "$script_dir/.env" ]]; then
    options=(--quiet --env-file "$script_dir/.env")
fi
exec "$uv" run --locked "${options[@]}" --script "$script_dir/src/system.py" "$@"
