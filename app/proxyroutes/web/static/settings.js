"use strict";
// Settings dialog: which proxy to read and how to connect to it. Loaded after app.js, whose helpers it uses.
const form = document.getElementById("settings-form");
const KINDS = {
  opnsense: {
    name: "OPNsense", login: true, about: "Caddy or Traefik plugin", url: "https://192.168.1.1", key: "API key", secret: "API secret",
    help: "Create the key in OPNsense: System > Access > Users > API keys. Its user needs the privilege for the chosen plugin.",
  },
  traefik: {
    name: "Traefik", about: "Standalone, through its API", url: "http://traefik:8080", key: "User (optional)", secret: "Password (optional)",
    help: "The Traefik API must be enabled. Fill in the user and password only if the API asks for them.",
  },
  npm: {
    name: "Nginx Proxy Manager", login: true, about: "Through its admin address", url: "http://npm:81", key: "Email", secret: "Password",
    help: "Use a separate account that can only view proxy hosts, with visibility set to all items and without two-factor login.",
  },
  caddy: {
    name: "Caddy", about: "Standalone, through its admin API", url: "http://caddy:2020", key: "User (optional)", secret: "Password (optional)",
    help: "The admin API has no password and can change everything. Open it for reading only, as shown in the README, and never on a public port.",
  },
};
// The two OPNsense plugins keep their old names; the others are "<kind>_api".
const kindOf = (source) => (source.endsWith("_api") ? source.slice(0, -4) : "opnsense");
let savedSettings = null;   // what the server has
let kind = "opnsense";
let checks = 0;             // only the answer of the last test is shown

function kindButtons(choose, current) {
  return Object.entries(KINDS).map(([id, k]) => el("button", {
    type: "button", class: id === current ? "active" : "", ...(current ? { "aria-pressed": String(id === current) } : {}), onclick: () => choose(id),
  }, el("b", {}, k.name), el("small", {}, k.about)));
}

async function openSettings(startWith) {
  try {
    savedSettings = await api("GET", "/api/settings");
  } catch (e) {
    if (e.status === 401) return showLogin();
    setStatus("Settings could not be read: " + e.message, true);
    return;
  }
  showKind(startWith || kindOf(savedSettings.source));
  $("password-box").replaceChildren(...passwordSettings(savedSettings.password_set));
  showLook();
  showTab("source");
  $("settings").showModal();
}

// The saved values belong to the saved kind only; another kind starts empty.
function showKind(id) {
  kind = id;
  const k = KINDS[id];
  const saved = kindOf(savedSettings.source) === id ? savedSettings : null;
  $("settings-kinds").replaceChildren(...kindButtons((next) => {
    showKind(next);
    $("settings-kinds").querySelector(".active").focus();   // the clicked button was replaced
  }, id));
  for (const node of form.querySelectorAll(".opnsense-only")) node.hidden = id !== "opnsense";
  $("key-label").textContent = k.key;
  $("secret-label").textContent = k.secret;
  $("settings-help").textContent = k.help;
  form.plugin.value = saved && id === "opnsense" ? saved.source : "caddy";
  form.url.placeholder = k.url;
  form.url.value = saved ? saved.url : "";
  form.api_key.value = saved ? saved.api_key : "";
  form.apikey_file.value = "";
  form.api_secret.value = "";
  form.verify_tls.checked = saved ? saved.verify_tls : true;
  formChanged();
}

// The stored secret is only kept for the same server and TLS check: changing either needs it typed again.
function formChanged() {
  const s = savedSettings;
  const usable = s.secret_set && kindOf(s.source) === kind && form.url.value.trim().replace(/\/+$/, "") === s.url
    && !(s.verify_tls && !form.verify_tls.checked);
  const wanted = KINDS[kind].login || form.api_key.value.trim() !== "";
  form.api_key.required = Boolean(KINDS[kind].login);
  form.api_secret.required = wanted && !usable;
  form.api_secret.placeholder = wanted && usable ? "(unchanged)" : "";
  checks++;
  showResult(null);
}

function formValues() {
  return {
    source: kind === "opnsense" ? form.plugin.value : kind + "_api", url: form.url.value, api_key: form.api_key.value,
    api_secret: form.api_secret.value, verify_tls: form.verify_tls.checked,
  };
}

function showResult(good, title, text, skipped = []) {
  const box = $("settings-msg");
  box.className = good === null ? "" : good ? "good" : "bad";
  box.replaceChildren();
  if (good === null) return;
  box.append(el("b", {}, title), text);
  if (skipped.length) {
    box.append(el("details", {}, el("summary", {}, skipped.length + (skipped.length === 1 ? " entry has" : " entries have") + " no card"),
      ...skipped.map((s) => el("p", {}, el("code", {}, s.name), ": " + s.reason))));
  }
  box.scrollIntoView({ block: "nearest" });
}

$("settings-test").addEventListener("click", async () => {
  if (!form.reportValidity()) return;
  const mine = ++checks;
  $("settings-test").disabled = true;
  try {
    const r = await api("PUT", "/api/settings/test", formValues());
    if (mine !== checks) return;
    if (r.error) showResult(false, "No connection to " + KINDS[kind].name, r.error);
    else showResult(true, "Connected to " + KINDS[kind].name, r.sites + (r.sites === 1 ? " site found" : " sites found"), r.skipped);
  } catch (e) {
    if (mine === checks) showResult(false, "Not tested", e.message);
  } finally {
    $("settings-test").disabled = false;
  }
});

form.addEventListener("input", (e) => {
  if (e.target === form.apikey_file) {
    // key=/secret= from the text of the apikey.txt file received from OPNsense
    const text = form.apikey_file.value;
    const key = /^\s*key\s*=\s*(\S+)/m.exec(text);
    const secret = /^\s*secret\s*=\s*(\S+)/m.exec(text);
    if (key) form.api_key.value = key[1];
    if (secret) form.api_secret.value = secret[1];
  }
  formChanged();
});
$("btn-settings").addEventListener("click", () => openSettings());
$("settings-close").addEventListener("click", () => $("settings").close());
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("PUT", "/api/settings", formValues());
    $("settings").close();
    await saving;
    await load(true);
  } catch (err) {
    showResult(false, "Not saved", err.message);
  }
});
