#!/usr/bin/env bash
# Full release check: tests, rules, package, clean install from the archive,
# persistence across a restart, and rollback. Everything lives in dist/verify (inside the project).
# Needs a .env with BASE_IMAGE (the image must exist locally).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
. deploy/lib.sh
require_cmd docker; require_cmd curl
load_env "${ENV_FILE:-$ROOT/.env}" BASE_IMAGE

V="$ROOT/dist/verify"
FW=proxyroutes-verify-fw
cleanup() {
  docker rm -f "$FW" >/dev/null 2>&1 || true
  if [ -f "$V/inst/.current" ]; then (cd "$V/inst" && APP_VERSION="$(cat .current)" docker compose down -t 1 >/dev/null 2>&1) || true; fi
}
trap cleanup EXIT
step() { echo; echo "== $*"; }
http() { curl -fsS --max-time 10 "$@"; }

step "tests + rules"
scripts/test.sh all
scripts/check-rules.sh

step "packages: old version (0.0.0-verify) and current"
rm -rf "$V"; mkdir -p "$V"
echo "0.0.0-verify" > "$V/VERSION.old"
VERSION_FILE="$V/VERSION.old" scripts/package.sh
scripts/package.sh
VERSION="$(cat VERSION)"
tar -xzf "dist/proxyroutes-0.0.0-verify.tar.gz" -C "$V" && mv "$V/proxyroutes-0.0.0-verify" "$V/old"
tar -xzf "dist/proxyroutes-$VERSION.tar.gz" -C "$V" && mv "$V/proxyroutes-$VERSION" "$V/new"

step "clean install from the archive"
PORT=18080
mkdir -p "$V/inst"
cp -r "$V/old/." "$V/inst/"
cat > "$V/inst/.env" <<ENV
BASE_IMAGE=$BASE_IMAGE
HOST_BIND_ADDR=127.0.0.1
HOST_PORT=$PORT
DATA_PATH=$V/data
APP_UID=$(id -u)
APP_GID=$(id -g)
CACHE_SECONDS=0
ALLOWED_HOSTS=start.example.lan
ENV
"$V/inst/deploy.sh"
"$V/inst/status.sh"
[ "$(http "http://127.0.0.1:$PORT/healthz")" = ok ] || die "healthz"

step "update to $VERSION"
cp "$V/new/docker-compose.yml" "$V/new/deploy.sh" "$V/inst/"
cp "$V/new/image.tar" "$V/new/checksums.sha256" "$V/new/VERSION" "$V/inst/"
"$V/inst/deploy.sh"
"$V/inst/status.sh" | grep -q "version=$VERSION" || die "the version was not updated"

http "http://127.0.0.1:$PORT/api/state" | grep -q "\"version\": \"$VERSION\"" || die "the page does not show version $VERSION"

step "host names"
code() { curl -s -o /dev/null --max-time 10 -w '%{http_code}' -H "Host: $1" "http://127.0.0.1:$PORT/api/state"; }
[ "$(code start.example.lan)" = 200 ] || die "the allowed name was refused"
[ "$(code evil.example)" = 421 ] || die "a foreign name was served"

step "simulated OPNsense + settings + layout"
docker run -d --name "$FW" --network proxyroutes_default -v "$ROOT/tests:/t:ro" --entrypoint python "proxyroutes:$VERSION" /t/fake_opnsense.py 8443 >/dev/null
FWIP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$FW")"
sleep 1
JSON=(-H 'Content-Type: application/json')
http -X PUT "${JSON[@]}" -d "{\"url\":\"http://$FWIP:8443\",\"api_key\":\"k\",\"api_secret\":\"verify-secret\",\"verify_tls\":true}" "http://127.0.0.1:$PORT/api/settings" >/dev/null
STATE="$(http "http://127.0.0.1:$PORT/api/state?refresh=1")"
echo "$STATE" | grep -q '"error": null' || die "state has an error: $STATE"
echo "$STATE" | grep -q 'grafana.example.lan' || die "cards are missing: $STATE"
http -X PUT "${JSON[@]}" -d '{"groups":[{"id":"g1","name":"Test"}],"items":[{"id":"p1","group":"g1","hidden":false,"title":"Chosen","label":"Grafana","url":"https://grafana.example.lan"}]}' "http://127.0.0.1:$PORT/api/layout" >/dev/null

step "switch from Caddy to Traefik"
http -X PUT "${JSON[@]}" -d "{\"source\":\"traefik\",\"url\":\"http://$FWIP:8443\",\"api_key\":\"k\",\"verify_tls\":true}" "http://127.0.0.1:$PORT/api/settings" >/dev/null
http "http://127.0.0.1:$PORT/api/state?refresh=1" | grep -q 'v6.example.lan' || die "the Traefik sites are missing"

step "standalone proxies: test without saving"
for want in traefik_api:9 npm_api:4 caddy_api:10; do
  TEST="$(http -X PUT "${JSON[@]}" -d "{\"source\":\"${want%:*}\",\"url\":\"http://$FWIP:8443\",\"api_key\":\"view@example.lan\",\"api_secret\":\"p\"}" "http://127.0.0.1:$PORT/api/settings/test")"
  echo "$TEST" | grep -q "\"sites\": ${want#*:}," || die "${want%:*} was not read: $TEST"
done
http "http://127.0.0.1:$PORT/api/settings" | grep -q '"source": "traefik"' || die "the test changed the saved settings"

step "password"
http -X PUT "${JSON[@]}" -d '{"new":"verify-password"}' -c "$V/cookies" "http://127.0.0.1:$PORT/api/password" >/dev/null
[ "$(code 127.0.0.1)" = 401 ] || die "the page is open although a password is set"
http() { curl -fsS --max-time 10 -b "$V/cookies" "$@"; }

step "persistence after restart"
(cd "$V/inst" && APP_VERSION="$VERSION" docker compose restart -t 1 >/dev/null)
sleep 3
http "http://127.0.0.1:$PORT/api/settings" | grep -q '"secret_set": true' || die "settings did not persist"
http "http://127.0.0.1:$PORT/api/settings" | grep -q 'verify-secret' && die "the secret was exposed"
http "http://127.0.0.1:$PORT/api/state" | grep -q '"custom_title": "Chosen"' || die "the layout did not persist"
http "http://127.0.0.1:$PORT/api/state" | grep -q '"id": "p1"' && die "the card did not keep its place after the switch"
[ "$(stat -c %a "$V/data/settings.json")" = 600 ] || die "settings.json does not have 600 permissions"

[ "$(code 127.0.0.1)" = 401 ] || die "the password did not persist"
http -X PUT "${JSON[@]}" -d '{"current":"verify-password","new":""}' "http://127.0.0.1:$PORT/api/password" >/dev/null

step "rollback"
"$V/inst/rollback.sh"
"$V/inst/status.sh" | grep -q 'version=0.0.0-verify' || die "rollback did not return to the old version"
http "http://127.0.0.1:$PORT/api/state" | grep -q '"custom_title": "Chosen"' || die "data lost on rollback"

step "RELEASE OK ($VERSION)"
