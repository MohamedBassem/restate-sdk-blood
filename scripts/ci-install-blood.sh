#!/bin/sh
set -eu
version=0.0.19
curl -fsSL --retry 3 -o "$RUNNER_TEMP/install-blood.sh" "https://raw.githubusercontent.com/anomalyco/blood/v$version/tools/install/install.sh"
sh "$RUNNER_TEMP/install-blood.sh" --version "$version"
echo "$HOME/.blood/bin" >> "$GITHUB_PATH"
