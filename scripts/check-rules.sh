#!/usr/bin/env bash
# Automated checks: external URLs, paths outside the project, secrets.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
FAIL=0
check() { # description, regex, files...
  local desc="$1" re="$2"; shift 2
  local hits
  # www.w3.org/... is only an SVG namespace identifier, not a network call.
  hits="$(grep -rnIE --exclude-dir=__pycache__ "$re" "$@" 2>/dev/null | grep -v 'www\.w3\.org/' || true)"
  if [ -n "$hits" ]; then echo "$hits"; echo "^^ VIOLATION: $desc" >&2; FAIL=1; fi
}
SRC=(app Dockerfile compose.yaml deploy scripts/build.sh scripts/package.sh scripts/test.sh)
check "external URL in code (CDN/services)" 'https?://[a-z0-9.-]+\.[a-z]{2,}' "${SRC[@]}" --include='*.py' --include='*.js' --include='*.html' --include='*.css'
check "path escaping the project (..)" '(^|[^.])\.\./' scripts deploy app Dockerfile compose.yaml
check "hardcoded user path" '/home/[a-z]' app deploy scripts Dockerfile
check "probable secret in the repo" '(api_secret|password|token)["'"'"' ]*[:=]["'"'"' ]*[A-Za-z0-9+/]{16,}' app deploy
[ ! -f .env ] || grep -q '^\.env$' .gitignore || { echo "VIOLATION: .env is not in .gitignore" >&2; FAIL=1; }
[ "$FAIL" = 0 ] && echo "check-rules: OK"
exit "$FAIL"
