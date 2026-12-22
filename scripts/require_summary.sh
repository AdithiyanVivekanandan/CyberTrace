#!/usr/bin/env bash
# Runs a command and fails unless it exits 0 and its last line is exactly the expected summary.
# Usage: require_summary.sh "<expected last line>" command [arguments]
set -eu -o pipefail
expected=$1
shift
output=$(mktemp)
trap 'rm -f "$output"' EXIT
"$@" | tee "$output"
if [ "$(tail -n 1 "$output")" != "$expected" ]; then
  echo "database checks did not end with: $expected" >&2
  exit 1
fi
