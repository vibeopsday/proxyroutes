#!/usr/bin/env bash
# Goes back to the previous version (its image must still exist locally).
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
. ./lib.sh
require_cmd docker
[ -f .previous ] || die "no previous version is recorded"
PREV="$(cat .previous)"
docker image inspect "proxyroutes:$PREV" >/dev/null 2>&1 || die "image proxyroutes:$PREV no longer exists locally"
load_env "${ENV_FILE:-$DIR/.env}" HOST_BIND_ADDR DATA_PATH APP_UID APP_GID
export APP_VERSION="$PREV"
docker compose up -d --wait --wait-timeout 60 || die "rollback failed"
CUR="$(cat .current)"
echo "$PREV" > .current
echo "$CUR" > .previous
echo "Rolled back to $PREV"
