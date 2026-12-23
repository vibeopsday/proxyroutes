# Security

Please report a vulnerability privately, through the *Security* tab of the repository, not in a public issue. Only the latest version gets fixes.

## What to know
- The page speaks plain HTTP. Outside a trusted network, put it behind your proxy with HTTPS and set a password.
- Until a password is set, anyone who can open the page can change the settings and set the password first. If that happens, delete `auth.json` from the data volume. A stored credential is never shown, and never sent to another address or kind of server than the one it was entered for.
- The password is stored as a scrypt hash. After five wrong tries from an address, one try every 30 seconds is accepted from it; behind a reverse proxy all visitors share one address. Logging out ends the sessions on all devices.
- Proxy credentials are kept in `settings.json` in the data volume, readable only by the container's user, not encrypted: the program needs them to log in. Use an account or key that can only read.
- Certificates are not verified when checking sites and fetching icons, because internal servers often have self-signed ones. No credentials are sent there. The connection to the proxy itself is verified, unless you turn that off.
- Browsers share cookies between ports of the same host name. Do not run untrusted services under the name you use for ProxyRoutes.
