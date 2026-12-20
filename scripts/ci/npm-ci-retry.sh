#!/usr/bin/env bash
# Run npm ci with a private per-invocation cache and retry only transient npm failures.
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: npm-ci-retry.sh <working-directory> [npm arguments...]" >&2
  exit 2
fi

working_directory=$1
shift
if [[ ! -d "$working_directory" ]]; then
  echo "npm working directory does not exist: $working_directory" >&2
  exit 2
fi

cache_dir=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/npm-ci-cache.XXXXXX")
trap 'rm -rf -- "$cache_dir"' EXIT

max_attempts=3
for ((attempt = 1; attempt <= max_attempts; attempt++)); do
  log_file=$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/npm-ci-log.XXXXXX")
  status=0
  npm --cache "$cache_dir" --prefix "$working_directory" ci --ignore-scripts "$@" >"$log_file" 2>&1 || status=$?
  if (( status == 0 )); then
    cat "$log_file"
    rm -f -- "$log_file"
    exit 0
  fi
  cat "$log_file" >&2
  if (( attempt == max_attempts )) || ! grep -Eiq 'EEXIST|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|EAI_FAIL|socket hang up|network timeout|fetch failed' "$log_file"; then
    rm -f -- "$log_file"
    exit "$status"
  fi
  rm -f -- "$log_file"
  echo "Transient npm install failure (attempt $attempt/$max_attempts); retrying with an isolated cache." >&2
  sleep "$attempt"
done
