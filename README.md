# ProxyRoutes Dashboard

**The dashboard that fills itself from your reverse proxy.** Point it at Traefik, Caddy, Nginx Proxy Manager or OPNsense, and every site gets a card with its icon and a live status light. Add a site to the proxy and the card appears on its own; nothing to list by hand.

![Cards grouped by topic](docs/screenshots/cards.png)

- Move, group, rename and hide cards; 1–4 columns, compact or normal; light, dark and full-screen modes; works on a phone.
- Reads the proxy, never changes it. No telemetry, no CDN, no accounts elsewhere: it contacts only your proxy, the servers behind it and your sites.
- Edit with a preview: nothing is saved until you press *Done*.
- One small container, Python standard library only, no database.

![Changing a card](docs/screenshots/edit.png)

## Install
```bash
mkdir proxyroutes && cd proxyroutes
curl -fO https://raw.githubusercontent.com/vibeopsday/proxyroutes/main/compose.yaml
docker compose up -d
```
Open `http://<this machine>:8080`, choose your proxy, fill in its address and press *Test connection*. To open the page under a name such as `start.example.com`, add that name to `ALLOWED_HOSTS` in `compose.yaml`.

![First start](docs/screenshots/first-start.png)

| Source | What it needs |
|---|---|
| Traefik (v3) | the Traefik API enabled; user and password only if the API asks for them |
| Nginx Proxy Manager | its admin address, email and password |
| Caddy (v2) | its admin API opened for reading (see below) |
| OPNsense with the os-caddy or os-traefik plugin | URL, API key and secret (*System > Access > Users > API keys*; the user needs the privilege for the plugin) |

Tested with Traefik 3.8, Nginx Proxy Manager 2.17, Caddy 2.11 and OPNsense, on x86-64, in Firefox. Not tested: ARM (such as a Raspberry Pi), Traefik 2, Kubernetes.

If the proxy runs in Docker on the same machine, attach ProxyRoutes to its network, so that it can reach the proxy by container name.

## Password
Without a password, anyone who can open the page sees your sites and can change the settings. Set one on the first page or in *Settings > Page*; do so before the page is reachable from outside your network, and put it behind HTTPS there. A session lasts 30 days. Forgotten password: delete `auth.json` from the data volume.

## Setting up the sources
### Standalone Traefik
- Enable the API (`api: {}`) and give the dashboard its address. `insecure: true` opens it without a password on port 8080: use it only on a private Docker network shared with the dashboard, and do not publish that port. Otherwise publish `api@internal` through a router with the `basicAuth` middleware and enter that user and password. Login pages (SSO) in front of the API are not supported.
- One card per exact host name in the `Host(...)` rules. Wildcards, `HostRegexp` and rules without a host have no address to open; *Test connection* lists them.
- Entry points named `web` and `websecure` mean ports 80 and 443; for others the port in Traefik's configuration is used. If yours is published under another port, press *Edit*, then the card, and fill in the full address under *Opens*.

### Nginx Proxy Manager
Create a separate user with *Item Visibility: All Items*, *Proxy Hosts: View Only* and everything else hidden, without two-factor login, and enter its email and password. With visibility limited to its own items the list is empty. The dashboard only logs in and reads the proxy hosts.

### Standalone Caddy
The Caddy admin API has no password and can change everything, so do not open it to the network. Leave it on its default (`localhost`) and add this to the Caddyfile; it lets through only the reading of the web sites:
```
:2020 {
	@read {
		method GET
		path /config/apps/http
	}
	handle @read {
		reverse_proxy localhost:2019 {
			header_up Host {upstream_hostport}
		}
	}
	respond 403
}
```
Then enter `http://<caddy>:2020`, on a private Docker network shared with the dashboard. That part of the configuration can hold password hashes (`basic_auth`), so do not publish the port; with `basic_auth` on this block, enter its user and password in Settings. Sites that only redirect or answer with fixed text get no card.

### Lights of the standalone sources
The dashboard opens the site's own address, so its container must resolve and reach those names. Green = the site answers (a login page counts), red = 502, 503, 504 or no answer, grey = the name does not resolve from the dashboard. For OPNsense the server behind the site is checked directly.

## Configuration
All optional, set as environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `ALLOWED_HOSTS` | none | names the page is opened with (comma separated, no scheme or port); other names get HTTP 421. IP addresses and `localhost` always work |
| `POLL_SECONDS` | 30 | page refresh interval, only while a tab is open |
| `CACHE_SECONDS` | 5 | server-side cache for calls to the source |
| `SOURCE_TIMEOUT` | 10 | timeout for calls to the source |
| `HEALTH_TIMEOUT` | 3 | timeout for site checks and icon discovery |

## Update, backup
Update: `docker compose pull && docker compose up -d`. Everything you set is in the `data` volume: `settings.json` (with the proxy credentials), `layout.json` and `auth.json`. Backup: `docker compose cp proxyroutes:/data ./backup`. Restore: copy the files back and restart.

## Offline install
`scripts/package.sh` makes `dist/proxyroutes-<version>.tar.gz`, with the image inside, for a machine without internet access:
```bash
tar -xzf proxyroutes-<version>.tar.gz && cd proxyroutes-<version>
cp env.example .env   # fill in
./deploy.sh           # verifies the checksum, loads the image, starts, waits for the health check
./status.sh           # version + state
./rollback.sh         # back to the previous version
```
Update: unpack the new files over the old ones and run `./deploy.sh` again. The old `.env` stays valid.

## Development
Run your own copy: `git clone https://github.com/vibeopsday/proxyroutes && cd proxyroutes`, then `docker build -t ghcr.io/vibeopsday/proxyroutes . && docker compose up -d`.

Code lives in `app/proxyroutes`: `core/` (pure logic), `adapters/` (the sources, storage, probe, icons), `web/` (HTTP + static files, no build step). Python 3.12.

| Purpose | Command |
|---|---|
| Tests (unit + integration, no network) | `scripts/test.sh [unit\|integration\|all]` |
| The page on eight screen sizes, in a real Firefox | `scripts/test.sh ui` (needs Firefox on this machine) |
| Rule checks | `scripts/check-rules.sh` |
| Image and offline package (needs `.env` with `BASE_IMAGE`) | `scripts/build.sh`, `scripts/package.sh` |
| Full release check | `scripts/verify-release.sh` |

What is assumed about each proxy's API: [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md). Changes: [CHANGELOG.md](CHANGELOG.md). Security: [SECURITY.md](SECURITY.md). License: [MIT](LICENSE).

Traefik, Caddy, Nginx Proxy Manager and OPNsense are trademarks of their owners; this project is not affiliated with them.
