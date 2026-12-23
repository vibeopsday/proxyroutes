#!/usr/bin/env bash
# Produces dist/proxyroutes-<version>.tar.gz: image + compose + scripts + checksums.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
. deploy/lib.sh
"$ROOT/scripts/build.sh"
VERSION="$(cat "${VERSION_FILE:-$ROOT/VERSION}")"
OUT="$ROOT/dist"
PKG="$OUT/proxyroutes-$VERSION"
rm -rf "$PKG"; mkdir -p "$PKG"
docker save "proxyroutes:$VERSION" -o "$PKG/image.tar"
cp deploy/docker-compose.yml deploy/env.example deploy/lib.sh deploy/deploy.sh deploy/rollback.sh deploy/status.sh "$PKG/"
echo "$VERSION" > "$PKG/VERSION"
(cd "$PKG" && sha256sum image.tar docker-compose.yml lib.sh deploy.sh rollback.sh status.sh VERSION > checksums.sha256)
tar -C "$OUT" -czf "$OUT/proxyroutes-$VERSION.tar.gz" "proxyroutes-$VERSION"
rm -rf "$PKG"
echo "Package: $OUT/proxyroutes-$VERSION.tar.gz"
