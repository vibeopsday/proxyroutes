#!/usr/bin/env bash
# Prints the version and health state; exit code != 0 if not healthy.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
. ./lib.sh
require_cmd docker
[ -f .current ] || die "nothing installed from this directory"
load_env "${ENV_FILE:-$DIR/.env}" HOST_BIND_ADDR DATA_PATH APP_UID APP_GID
export APP_VERSION="$(cat .current)"
CID="$(docker compose ps -q proxyroutes)"
[ -n "$CID" ] || die "the container is not running"
HEALTH="$(docker inspect -f '{{.State.Health.Status}}' "$CID")"
echo "version=$APP_VERSION state=$HEALTH"
[ "$HEALTH" = healthy ]
