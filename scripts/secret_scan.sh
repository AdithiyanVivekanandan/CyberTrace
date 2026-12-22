#!/usr/bin/env bash
# Fails if git history or a file git would track holds a secret. Ignored files such as .env are never read.
set -eu -o pipefail
cd "$(dirname "$0")/.."
image=ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f # v8.30.1
if [ "$(git rev-parse --is-shallow-repository)" != false ]; then
  echo "secret scan needs the full git history" >&2
  exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/files"
git ls-files -z --cached --others --exclude-standard |
  while IFS= read -r -d '' path; do if [ -e "$path" ]; then printf '%s\0' "$path"; fi; done |
  tar --create --null --files-from=- | tar --extract --directory "$work/files"
docker image inspect "$image" >/dev/null 2>&1 || docker pull --quiet "$image" >/dev/null
# gitleaks exits 0 when it cannot read git history or a file, and says so only in a warning.
scan() {
  if ! docker run --rm --network none -v "$1:/scan:ro" "$image" "$2" /scan \
    --no-banner --no-color --log-level warn --redact --verbose --timeout 120 2>"$work/problems" || [ -s "$work/problems" ]; then
    cat "$work/problems" >&2
    echo "secret scan failed: $2" >&2
    exit 1
  fi
  echo "no secrets found: $2"
}
scan "$work/files" dir
scan "$PWD" git
