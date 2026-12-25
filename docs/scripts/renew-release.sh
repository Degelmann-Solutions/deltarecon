#!/usr/bin/env bash
# Does the mechanical part of renewing the documentation for a published release:
#
#   bash docs/scripts/renew-release.sh <version> [<folder of the recorded outputs>]
#
# It fetches the release (fetch-release.sh), writes its number and the SHA-256 of
# both archives into src/release.json, and replaces the captures by the outputs
# that the release run on GitHub recorded, its artifacts `output-linux` and
# `output-windows`. The second argument names a folder that holds these two as
# folders, for outputs recorded by hand. The last line it prints is the folder
# to give to `npm run check:release -- --search`. The text of the pages is the
# other part; see "Renewing the documentation for a release" in README.md.
set -euo pipefail
version=${1:?usage: renew-release.sh <version> [<folder of the recorded outputs>]}
outputs=${2:-}
docs=$(cd "$(dirname "$0")/.." && pwd)
actions=repos/Degelmann-Solutions/deltarecon/actions
if [ -z "$outputs" ]; then
  outputs=$(mktemp -d)
  commit=$(git -C "$docs" rev-parse --verify "v$version^{commit}")
  run=$(gh api "$actions/workflows/release.yml/runs?event=push&head_sha=$commit" --jq '.workflow_runs[0].id')
  for name in output-linux output-windows; do
    artifact=$(gh api "$actions/runs/$run/artifacts" --jq ".artifacts[] | select(.name == \"$name\") | .id")
    gh api "$actions/artifacts/$artifact/zip" > "$outputs/$name.zip"
    unzip -q "$outputs/$name.zip" -d "$outputs/$name"
  done
fi
search=$(bash "$docs/scripts/fetch-release.sh" "$version" | tail -n 1)

sums=$docs/../dist/release-v$version/SHA256SUMS
printf '{\n  "version": "%s",\n  "sha256": {\n    "windows": "%s",\n    "linux": "%s"\n  }\n}\n' "$version" \
  "$(awk '/windows-msvc\.zip$/ {print $1}' "$sums")" "$(awk '/linux-gnu\.tar\.gz$/ {print $1}' "$sums")" \
  > "$docs/src/release.json"

rm -r "$docs"/src/captures/v*
mkdir "$docs/src/captures/v$version"
cp -R "$outputs"/output-linux/. "$outputs"/output-windows/. "$docs/src/captures/v$version/"
echo "$search"
