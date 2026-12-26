#!/usr/bin/env sh
# Partial/sparse clone of qldpc-challenge to keep the working tree small.
# Usage: ./scripts/clone-sparse.sh [DIR] [--no-circuits]
set -eu

USAGE="Usage: clone-sparse.sh [DIR] [--no-circuits]"
URL="https://github.com/unitaryfoundation/qldpc-challenge.git"
DIR=""
NO_CIRCUITS=0
for arg in "$@"; do
  case "$arg" in
    --no-circuits) NO_CIRCUITS=1 ;;
    -*) echo "unknown option: $arg" >&2; echo "$USAGE" >&2; exit 2 ;;
    *)
      if [ -n "$DIR" ]; then echo "more than one directory: $DIR, $arg" >&2; echo "$USAGE" >&2; exit 2; fi
      DIR="$arg" ;;
  esac
done
DIR="${DIR:-qldpc-challenge}"

git clone --filter=blob:none --sparse "$URL" "$DIR"
cd "$DIR"
# ./qldpc does not start without cli, verify, schema and research. The website's
# Participate box shows this same line and the hooks line below;
# site/test_stabilizer_board.py compares them.
git sparse-checkout set codes notes fieldnotes repro certs research verify schema cli site receipts decode .githooks
if [ "$NO_CIRCUITS" = "0" ]; then
  git sparse-checkout add circuits
fi
git config core.hooksPath .githooks
echo "Cloned into $DIR (sparse, core.hooksPath=.githooks). Add paths with: git sparse-checkout add <path>"
