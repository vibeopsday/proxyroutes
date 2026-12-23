# Helpers shared by the deploy scripts. Include with `source`.
die() { echo "ERROR: $*" >&2; exit 1; }

require_cmd() { command -v "$1" >/dev/null 2>&1 || die "missing command: $1"; }

# load_env <file> <VAR>...  — loads the file and checks the mandatory variables.
load_env() {
  local file="$1"; shift
  [ -f "$file" ] || die "configuration file not found: $file (copy env.example)"
  set -a; . "$file"; set +a
  local v
  for v in "$@"; do
    [ -n "${!v:-}" ] || die "variable $v is missing from $file"
  done
}
