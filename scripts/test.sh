#!/usr/bin/env bash
# Usage: scripts/test.sh [unit|integration|all|ui]   (default: all; ui needs Firefox)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT/app" PYTHONDONTWRITEBYTECODE=1
case "${1:-all}" in
  unit)        python3 -m unittest discover -s tests/unit -t . ;;
  integration) python3 -m unittest discover -s tests/integration -t . ;;
  all)         python3 -m unittest discover -s tests -t . ;;
  ui)
    command -v firefox >/dev/null || { echo "the ui tests need Firefox on this machine" >&2; exit 1; }
    python3 -m unittest discover -s tests/ui -t . -p 'check_*.py' ;;
  *) echo "Usage: $0 [unit|integration|all|ui]" >&2; exit 2 ;;
esac
