#!/usr/bin/env bash
# Fetches a published release as `npm run check:release` needs it:
#
#   bash docs/scripts/fetch-release.sh <version>
#
# It writes dist/release-v<version>/ in the repository, which must not exist:
# both archives, SHA256SUMS, the text of the release page (release-notes.md) and
# both packages unpacked. Then it runs the guided demo of the Linux package once,
# in a copy outside that folder, since the check compares what the package folder
# holds. The last line it prints is the folder to give to --search. It needs
# Linux on x86-64 with curl, unzip and gh.
set -euo pipefail
version=${1:?usage: fetch-release.sh <version>}
repository=$(cd "$(dirname "$0")/../.." && pwd)
name=Degelmann-Solutions/deltarecon
folder=$repository/dist/release-v$version
mkdir -p "$repository/dist"
mkdir "$folder"
cd "$folder"
address=https://github.com/$name/releases/download/v$version
curl -fsSLO "$address/SHA256SUMS"
while read -r _ archive; do curl -fsSLO "$address/$archive"; done < SHA256SUMS
sha256sum -c SHA256SUMS >&2
# The page of GitHub sends the text back with CRLF when the release is published there.
gh api "repos/$name/releases/tags/v$version" --jq .body | tr -d '\r' > release-notes.md
tar -xzf ./*.tar.gz
unzip -q ./*.zip
demo=$(mktemp -d)
tar -xzf ./*.tar.gz -C "$demo"
cd "$demo"/*/
./quickstart --lang en --no-pause >&2
ls -d "$PWD"/runs/quickstart-*/search
