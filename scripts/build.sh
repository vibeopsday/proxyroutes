#!/usr/bin/env bash
# Builds the image proxyroutes:<version>. No network access: BASE_IMAGE must exist locally.
# Config: ENV_FILE (default ./.env, with BASE_IMAGE), VERSION_FILE (default ./VERSION).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
. deploy/lib.sh
require_cmd docker
load_env "${ENV_FILE:-$ROOT/.env}" BASE_IMAGE
docker image inspect "$BASE_IMAGE" >/dev/null 2>&1 \
  || die "base image $BASE_IMAGE does not exist locally; load it with 'docker load -i <file>'"
VERSION="$(cat "${VERSION_FILE:-$ROOT/VERSION}")"
docker build --pull=false --build-arg "BASE_IMAGE=$BASE_IMAGE" -t "proxyroutes:$VERSION" .
echo "Image built: proxyroutes:$VERSION"
