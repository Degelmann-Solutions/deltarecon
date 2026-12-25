#!/usr/bin/env bash
# Records every program output the documentation shows, from the Linux package of
# a release: the guided demo in both languages, and the page "Your own
# calculations on the reference model" with capture-own-calculations.sh.
#
#   bash docs/scripts/capture-release.sh <archive .tar.gz> <target folder>
#
# The target folder must not exist. It gets the files this platform has in
# src/captures/v<version>/, and order.txt. The commands of the own calculations
# are read from the present captures.
set -euo pipefail
if [ $# -ne 2 ] || [ ! -f "$1" ]; then
  echo "usage: capture-release.sh <archive .tar.gz> <target folder>" >&2
  exit 2
fi
scripts=$(cd "$(dirname "$0")" && pwd)
commands=$(cd "$scripts"/../src/captures/v*/own-calculations && pwd)
mkdir "$2"
target=$(cd "$2" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xzf "$1" -C "$work"
cd "$work"/*/
# The own calculations read the one demo folder there is, so the second language runs after them.
./quickstart --lang en --no-pause > "$target/linux-en.txt"
bash "$scripts/capture-own-calculations.sh" "$commands" "$target/own-calculations"
cp "$commands/order.txt" "$target/own-calculations/"
./quickstart --lang de --no-pause > "$target/linux-de.txt"
# A command the release no longer takes as the page types it ends with another exit status.
if ! diff <(grep "^exit status: " "$commands"/*-linux.txt | sed 's#.*/##') \
          <(grep "^exit status: " "$target"/own-calculations/*-linux.txt | sed 's#.*/##'); then
  echo "capture-release: a command of the own calculations ends otherwise than before; change it in the captures and on both pages" >&2
  exit 1
fi
