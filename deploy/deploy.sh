#!/usr/bin/env bash
# Installs/updates ProxyRoutes from the package (run from the package directory).
# Config: ENV_FILE (default ./.env). Idempotent: running it again reconciles the state.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
. ./lib.sh
require_cmd docker
docker compose version >/dev/null 2>&1 || die "missing docker compose"
for f in image.tar checksums.sha256 docker-compose.yml VERSION; do
  [ -f "$f" ] || die "incomplete package, missing $f"
done

sha256sum --quiet -c checksums.sha256 || die "invalid checksum; the package is corrupt"
load_env "${ENV_FILE:-$DIR/.env}" HOST_BIND_ADDR DATA_PATH APP_UID APP_GID
case "$DATA_PATH" in /*) ;; *) die "DATA_PATH must be an absolute path";; esac
[[ "${HOST_PORT:-8080}" =~ ^[0-9]+$ ]] || die "invalid HOST_PORT: $HOST_PORT"

APP_VERSION="$(cat VERSION)"; export APP_VERSION
mkdir -p "$DATA_PATH"
[ -w "$DATA_PATH" ] || [ "$(id -u)" = 0 ] || die "$DATA_PATH is not writable by the current user"
[ "$(id -u)" != 0 ] || chown "$APP_UID:$APP_GID" "$DATA_PATH"

CURRENT="$(cat .current 2>/dev/null || true)"
docker load -i image.tar >/dev/null
# Before 1.7.0 the image and the container were called "dashboard": keep the image for rollback and free the port.
OLD="$(docker ps -aq --filter label=com.docker.compose.project=dashboard --filter "label=com.docker.compose.project.working_dir=$DIR")"
if [ -n "$OLD" ] && [ -n "$CURRENT" ]; then
  docker tag "dashboard:$CURRENT" "proxyroutes:$CURRENT"
  docker rm -f $OLD >/dev/null
  docker network rm dashboard_default >/dev/null 2>&1 || true
fi
docker compose up -d --wait --wait-timeout 60 || die "startup failed; see 'docker compose logs' or run ./rollback.sh"
if [ "$CURRENT" != "$APP_VERSION" ]; then
  [ -z "$CURRENT" ] || echo "$CURRENT" > .previous
  echo "$APP_VERSION" > .current
fi
echo "ProxyRoutes $APP_VERSION started on $HOST_BIND_ADDR:${HOST_PORT:-8080} (data: $DATA_PATH)"
