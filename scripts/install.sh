#!/usr/bin/env bash
set -euo pipefail

case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        uv_arch=x86_64
        sender_arch=amd64
        uv_sha=f68d291c75783122dad58ab77def0e13f3233f358731db5d6d7e8715603b928f
        sender_sha=9e91a539e3ae1c436d499f216a1d7514b3c86cc7779032f41b2a05821d74b03a
        ;;
    Linux:aarch64|Linux:arm64)
        uv_arch=aarch64
        sender_arch=arm64
        uv_sha=4bb69cf95ed13f23713bb7bc09f241896ea0c75b7c557e615a20604b82f9c403
        sender_sha=78a5202e0737199208a0c3e8f7c123805634546b0a587b83303b973b7f56aca6
        ;;
    *) printf '%s\n' 'Use this installer on 64-bit Ubuntu. On Windows, use scripts\install.bat.' >&2; exit 1 ;;
esac

if ! command -v curl >/dev/null || ! command -v unzip >/dev/null || [[ ! -s /etc/ssl/certs/ca-certificates.crt ]]; then
    if (( EUID == 0 )); then
        apt=(apt-get)
    elif command -v sudo >/dev/null; then
        apt=(sudo apt-get)
    else
        printf '%s\n' 'Install ca-certificates, curl, and unzip, then rerun this script.' >&2
        exit 1
    fi
    "${apt[@]}" update
    "${apt[@]}" install -y --no-install-recommends ca-certificates curl unzip
fi

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
bridge_home="${COMMS_BRIDGE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/Comms Bridge}"
bin_dir="$bridge_home/bin"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT

uv_asset="uv-$uv_arch-unknown-linux-gnu"
sender_asset="tunnel-client-v0.0.21-linux-$sender_arch.zip"
curl --fail --silent --show-error --location --retry 2 -o "$stage/uv.tar.gz" \
    "https://github.com/astral-sh/uv/releases/download/0.13.5/$uv_asset.tar.gz"
curl --fail --silent --show-error --location --retry 2 -o "$stage/sender.zip" \
    "https://github.com/openai/tunnel-client/releases/download/v0.0.21/$sender_asset"
(cd -- "$stage" && printf '%s  %s\n' "$uv_sha" uv.tar.gz "$sender_sha" sender.zip | sha256sum --check)

tar -xzf "$stage/uv.tar.gz" -C "$stage"
unzip -q "$stage/sender.zip" -d "$stage/sender"
mkdir -p -- "$bin_dir" "$bridge_home/notices"
install -m 755 "$stage/$uv_asset/uv" "$bin_dir/uv"
install -m 755 "$stage/sender/tunnel-client" "$bin_dir/sender"
for notice in LICENSE NOTICE; do
    if [[ -f "$stage/sender/$notice" ]]; then
        install -m 644 "$stage/sender/$notice" "$bridge_home/notices/sender-$notice"
    fi
done

"$bin_dir/uv" sync --locked --script "$project_dir/src/system.py"
"$bin_dir/uv" --version
"$bin_dir/sender" --version
printf 'Installed Comms Bridge dependencies in %s\n' "$bin_dir"
