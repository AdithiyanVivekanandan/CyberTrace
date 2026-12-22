#!/usr/bin/env bash
# Fails if any file in db/baseline differs from the tested revision 3.
set -eu
cd "$(dirname "$0")/.."
sha256sum --quiet -c db/baseline.sha256 && echo "frozen baseline unchanged"
