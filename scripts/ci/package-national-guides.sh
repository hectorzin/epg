#!/usr/bin/env bash
# Validate national XMLTV files and create deterministic, byte-identical gzip siblings.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)

if [[ "${1:-}" == "--all" ]]; then
  GUIDE_DIR=${2:-"$ROOT/guides"}
  shopt -s nullglob
  XML_FILES=()
  for candidate in "$GUIDE_DIR"/guide-*.xml; do
    name=$(basename "$candidate")
    if [[ "$name" =~ ^guide-([a-z]{2}|arabic)\.xml$ ]]; then
      XML_FILES+=("$candidate")
    fi
  done
else
  XML_FILES=("$@")
fi

if [[ ${#XML_FILES[@]} -eq 0 ]]; then
  echo "Usage: package-national-guides.sh --all [guides-directory] | <guide-XX.xml> [guide-YY.xml ...]" >&2
  exit 2
fi

for xml in "${XML_FILES[@]}"; do
  name=$(basename "$xml")
  if [[ ! "$name" =~ ^guide-([a-z]{2}|arabic)\.xml$ ]]; then
    echo "::error::Not a national guide XML: $xml" >&2
    exit 2
  fi
  if [[ ! -s "$xml" ]]; then
    echo "::error::Refusing to package missing or empty XMLTV file: $xml" >&2
    exit 1
  fi
  python3 "$ROOT/scripts/xmltv_gzip.py" validate "$xml"
done

for xml in "${XML_FILES[@]}"; do
  python3 "$ROOT/scripts/xmltv_gzip.py" pack "$xml" "$xml.gz"
done
