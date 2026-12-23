# Assumptions

Marked (V) = may differ between versions of the plugin.

- The source plugin (Caddy or Traefik) is chosen in Settings; settings saved before 1.3.0 mean Caddy. Only the chosen plugin is read.
- (V) os-caddy plugin API: `GET /api/caddy/reverse_proxy/search_reverse_proxy` and `.../search_subdomain` (newer versions, snake_case) or `/api/caddy/ReverseProxy/searchReverseProxy` and `.../searchSubdomain` (older). They are tried in turn; 404 = that variant is missing.
- (V) Caddy fields used: `uuid`, `enabled`, `FromDomain`, `FromPort`, `Description`; for subdomains also `reverse` (uuid of the parent proxy, for the port). If they differ, only `app/proxyroutes/adapters/opnsense.py` and the fixtures in `tests/fixtures/` need changing.
- Caddy, URL scheme: empty port or 443 → `https://`, port 80 → `http://`, any other port → `https://domain:port` (Caddy's default behaviour). Wildcard domains (`*.x`) and disabled proxies produce no cards.
- (V) Caddy, the destination (the `ip:port` shown under the address) comes from `search_handle` (or `searchHandle`): fields `reverse` (proxy uuid), `subdomain` (subdomain uuid, empty for proxy handles), `ToDomain`, `ToPort`, `enabled`. The first enabled handle is used; if the endpoint is missing, the line stays empty.
- Caddy: addresses without a handler (no destination in OPNsense) are not shown; if the handle endpoint is missing, the app reports an error instead of showing an empty page.
- (V) os-traefik plugin API (read from the plugin source, 0.4.12): `GET /api/traefik/site/search_item`, fields `uuid`, `enabled`, `Domain`, `Host`, `Port`, `description`. If they change, only `app/proxyroutes/adapters/opnsense.py` and `tests/fixtures/traefik_sites.json` need changing.
- Traefik, address of a card: `https://` + `Domain` (the plugin serves every site over HTTPS on port 443). Disabled or incomplete sites produce no cards. Aliases, paths and redirects are not shown as cards.
- The app serves plain HTTP, with no TLS and an optional password (single user).
- The OPNsense API key is created manually (System > Access > Users > API keys); its user needs the privilege for the chosen plugin. os-traefik has only *Services: Traefik*, with no read-only variant; the dashboard itself only sends GET requests.
- The dashboard must reach OPNsense over the network (the URL entered in Settings).
- Per the OPNsense documentation (docs.opnsense.org/development/how-tos/api.html): HTTP Basic authentication with the key as user name and the secret as password, JSON, GET for reading. Grid endpoints accept `current`, `rowCount` (-1 = all) and `searchPhrase`.
- With an `https` address, the source needs a certificate from a public CA, or the TLS check turned off in Settings; custom CAs are not supported.
- Health check: the server opens a TCP connection to each site's server (the `ip:port` shown under the address), not to the public address (the proxy always answers that). Green light = the port accepts connections; red = refused/timeout/DNS failure. A missing port in a Caddy handle means 80. The container must be able to reach the backend IPs. Targets come only from OPNsense, never from the browser. The check does not depend on the backend scheme (http/https) and does not validate the application's response.
- A site that comes back with a new id (deleted and added again, or read from the other plugin after a switch) takes the place of the disappeared card with the same address, keeping group, title, icon, link and hidden state.
- Traefik, the destination (the `ip:port` shown under the address) is the site's `Host` and `Port`; extra servers are ignored.
- The card icon = the favicon of the service behind it: the server requests `/` on the server's `ip:port` (http, then https; TLS not verified, internal certificates), looks for `<link rel="icon">` and otherwise `/favicon.ico`; it accepts only images (checked on content, max 256 KB) from the same destination (redirects and links pointing at the public domain are mapped onto the backend, keeping only the path). Cached for 6 h (5 min when nothing was found). A service without a favicon, or whose favicon is behind authentication, keeps the letter. A manually chosen emoji takes priority.

## Standalone Traefik (checked against Traefik 3.8.3, file and Docker providers)
- `GET /api/entrypoints`, `/api/http/services` and `/api/http/routers`, with `per_page` and `page`; the `X-Next-Page` header is 1 on the last page. Only HTTP routers are read, not TCP or UDP. The Kubernetes provider and Traefik v2 use the same API but were not tried.
- A router names its service without `@provider` when both have the same provider. A weighted service shows its first server.
- Several routers for one host give one card: the whole site before a path, the standard port before others, https before http.
- `web` and `websecure` are taken as ports 80 and 443, because the API does not show published ports (Kubernetes and rootless installs listen on 8000 and 8443).
- `Host` inside a negated group, such as `!(Host(...) || Host(...))`, is read as a normal host.

## Nginx Proxy Manager (checked against 2.17.1)
- `POST /api/tokens` (`identity`, `secret`) gives a token valid for one day; `GET /api/nginx/proxy-hosts` lists the hosts. An invalid token answers 500, so any error with a kept token means one more login.
- https when the host has a certificate, on the standard ports 443 and 80. Redirection hosts, streams and custom locations are not read.
- An account with two-factor login gives an answer without a token (not tried).

## Standalone Caddy (checked against 2.11.9)
- Only `GET /config/apps/http` is read. HTTP 400 there means that Caddy has no web sites.
- A site is a host name that leads to `reverse_proxy` or `file_server`, at any depth; the first upstream is shown.
- https follows Caddy's automatic HTTPS: not on the HTTP port, not when it is disabled or the host is in `skip`, always with `tls_connection_policies`. `http_port` and `https_port` are taken as 80 and 443 outside.
