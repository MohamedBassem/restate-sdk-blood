#!/bin/sh
# Builds the shared-core shim and puts it where `pkg/restate/package.blood` links it from.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
case "$(uname -s)" in
    Darwin) os=macos ;;
    Linux) os=linux ;;
    *) echo "Unsupported platform: $(uname -s)" >&2; exit 1 ;;
esac
cargo build --release --locked --manifest-path "$root/core/Cargo.toml" --target-dir "$root/core/target"
mkdir -p "$root/pkg/restate/lib/$os"
cp "$root/core/target/release/librestate_blood_core.a" "$root/pkg/restate/lib/$os/"
