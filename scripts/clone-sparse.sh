#!/usr/bin/env sh
# Partial/sparse clone of qldpc-challenge to keep the working tree small.
# Usage: ./scripts/clone-sparse.sh [DIR] [--no-circuits]
set -eu

URL="https://github.com/unitaryfoundation/qldpc-challenge.git"
DIR="${1:-qldpc-challenge}"
NO_CIRCUITS=0
for arg in "$@"; do
  case "$arg" in
    --no-circuits) NO_CIRCUITS=1 ;;
  esac
done

git clone --filter=blob:none --sparse "$URL" "$DIR"
cd "$DIR"
if [ "$NO_CIRCUITS" = "1" ]; then
  git sparse-checkout set codes notes fieldnotes repro certs .githooks
else
  git sparse-checkout set codes circuits notes fieldnotes repro certs .githooks
fi
git config core.hooksPath .githooks
echo "Cloned into $DIR (sparse, core.hooksPath=.githooks). Add paths with: git sparse-checkout add <path>"
