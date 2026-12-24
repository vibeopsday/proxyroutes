# Changelog

## 1.9.2
- Cards now also open services that refuse visits coming from another site.

## 1.9.1
- Security: after logging out, TV mode could show the cards again until the page was reloaded. The page now forgets them.

## 1.9.0
- Edit: the page keeps its look and place. Press a card or a group to change it in a panel, or drag it.
- Edit: nothing is saved until Done. Preview shows the result, Cancel drops the changes.
- If another device changed the page meanwhile, you choose which version to keep.
- TV mode: your groups fill the screen, with the number of services up and down; what does not answer comes first.
- Settings > Page: one roomy row per setting.
- No more browser pop-ups for names and questions.

## 1.8.2
- The search field stays in place when Edit is pressed.
- On a tablet, Edit no longer scrolls sideways; on a phone, small buttons are easier to touch.
- Accent colors are darker on the light theme, to be readable.
- Cards of removed sites are dimmed again, and cards show a hand in Edit.

## 1.8.1
- New logo and page icon; on a phone the header fits on one row.

## 1.8.0
- Settings > Page: columns, theme, color, compact cards, server address on or off, together with the password.
- The version is shown next to the connection state, bottom right.

## 1.7.3
- The Settings window keeps one size, whatever it shows.

## 1.7.2
- Settings has two tabs, Source and Password, instead of one long page.

## 1.7.1
- Security: an icon link or redirect with a path starting with `//` could make the server contact another address than the site's own.
- Security: logging out ends every session; wrong passwords from one address no longer block the others.
- The offline package asks for `HOST_BIND_ADDR` again.

## 1.7.0
- New name: ProxyRoutes Dashboard, `proxyroutes` for short (before: Dashboard). The offline package moves an older installation over by itself.
- Optional password for the page.
- Install with `docker compose up -d`; every variable has a default. `SOURCE_TIMEOUT` replaces `OPNSENSE_TIMEOUT`, which still works.

## 1.6.0
- Nginx Proxy Manager and standalone Caddy as sources.

## 1.5.0
- Standalone Traefik as a source, first-start page, connection test.

## 1.4.1 and earlier
- OPNsense with the os-caddy or os-traefik plugin; groups, columns, icons, status lights.
