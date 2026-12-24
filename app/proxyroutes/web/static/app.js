"use strict";
// Client: reads the state only while the tab is visible; editing sends the full layout.
let state = null;      // the server response
let editing = false;
let preview = false;     // while editing: show the page as it will be
let saves = 0;           // layout saves started by this page
let timer = null;

const $ = (id) => document.getElementById(id);

// Display-only preferences kept in the browser (fine if they are missing).
const pref = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignored */ } },
};
let collapsed = new Set(pref.get("collapsed", []));
let query = "";
let lastSignature = "";   // what was last rendered; identical data means no DOM rebuild
let entered = false;      // the entry animation runs only once
let health = {};          // id -> {up: bool|null}, from /api/health
const ACCENTS = ["indigo", "emerald", "rose", "amber", "cyan"];

function hue(text) {
  let h = 0;
  for (const ch of text) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

function initials(it) {
  const words = title(it).split(".")[0].split(/[\s\-_]+/).filter(Boolean);
  return ((words[0] || "?")[0] + (words[1] ? words[1][0] : "")).toUpperCase();
}

function applyTheme() {
  const t = pref.get("theme", "auto");
  if (t === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
}

function applyAccent() {
  document.documentElement.dataset.accent = pref.get("accent", "indigo");
}

function tickClock() {
  const d = new Date();
  $("clock-time").textContent = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  $("clock-date").replaceChildren(el("span", {}, d.toLocaleDateString("en-GB", { weekday: "long" })), " ",
    el("span", {}, d.toLocaleDateString("en-GB", { day: "numeric", month: "long" })));
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  node.append(...children);
  return node;
}

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { status: res.status });
  return data;
}

async function load(force = false) {
  const before = saves;
  try {
    const fresh = await api("GET", "/api/state" + (force ? "?refresh=1" : ""));
    if (before !== saves) return;   // read before our own save: already out of date
    state = fresh;
  } catch (e) {
    if (e.status === 401) return showLogin();
    setStatus("Server unavailable: " + e.message, true);
    if (state) schedule();
    return;
  }
  // On first display we wait (at most 1.2 s) for the service states, so the entry animation is not interrupted.
  let arrived = false;
  const pending = loadHealth().then(() => { arrived = true; });
  if (!entered) await Promise.race([pending, new Promise((r) => setTimeout(r, 1200))]);
  const had = arrived;
  render();
  schedule();
  if (!had) pending.then(() => { if (!editing) render(); });
}

async function loadHealth() {
  if (!state || !state.configured) return;
  try {
    health = await api("GET", "/api/health");
  } catch { return; }
}

function schedule() {
  clearTimeout(timer);
  if (!editing && document.visibilityState === "visible") {
    timer = setTimeout(() => load(), state.poll_seconds * 1000);
  }
}

function setStatus(text, warn) {
  // Touch the DOM only when something changed, so a refresh with identical data is invisible.
  const s = $("status");
  const cls = "pill " + (warn ? "warn" : "ok");
  if (s.textContent !== text) { s.textContent = text; s.title = text; }
  if (s.className !== cls) s.className = cls;
}

// Subdomain only (files.nas.example.lan -> files.nas); the full domain stays in the tooltip and in search.
// IPs and domains without a subdomain are shown whole.
function shortName(it) {
  let name;
  try { name = new URL(it.url).hostname; } catch { return ""; }
  const parts = name.split(".");
  return parts.length > 2 && !/^[\d.]+$/.test(name) ? parts.slice(0, -2).join(".") : name;
}
function title(it) { return it.custom_title || shortName(it) || it.label || it.url; }
// Second line: the server behind the proxy (or the description if it is missing).
function subtitle(it) {
  if (!it.available) return "no longer in the proxy";
  return it.upstream || (it.label && it.label !== host(it) ? it.label : "");
}
function host(it) { try { return new URL(it.url).host; } catch { return ""; } }

const DOT_TITLE = { true: "Server reachable", false: "Server unreachable", null: "Not checked: the dashboard cannot resolve this name" };

const arranging = () => editing && !preview;

function avatarNode(it) {
  const avatar = el("span", { class: "avatar", "aria-hidden": "true" }, it.icon || initials(it));
  if (!it.icon && it.available && it.upstream) {
    // The logo of the service behind (favicon discovered by the server); if there is none, the letter stays.
    const img = el("img", { src: "/api/icon/" + encodeURIComponent(it.id), alt: "", loading: "lazy", draggable: "false" });
    img.addEventListener("load", () => avatar.classList.add("has-img"));
    img.addEventListener("error", () => img.remove());
    avatar.append(img);
  }
  avatar.style.setProperty("--h", hue(host(it) || it.id));
  return avatar;
}

function cardNode(it, index = 0) {
  const tag = arranging() || !it.available ? "div" : "a";
  const props = { class: "card" + (it.available ? "" : " unavailable") + (entered ? "" : " enter") };
  // a chosen link overrides the generated address
  if (tag === "a") { props.href = it.custom_link || it.url; props.target = "_blank"; props.rel = "noopener noreferrer"; }
  const st = it.available ? health[it.id] : null;
  const text = el("span", { class: "text" },
    el("span", { class: "title", title: host(it) }, title(it)),
    el("span", { class: "host" }, tv && isDown(it) ? "not answering" : subtitle(it)));
  const node = el(tag, props, avatarNode(it), text);
  node.style.setProperty("--i", Math.min(index, 20));
  if (st) node.append(el("i", { class: "dot " + (st.up === null ? "" : st.up ? "up" : "down"), title: DOT_TITLE[st.up] }));
  if (tv && isDown(it)) node.classList.add("bad");
  if (arranging()) editableCard(node, it);
  return node;
}

function groupNode(group, items, col = 0) {
  const key = group ? group.id : "_none" + col;
  const isCollapsed = collapsed.has(key) && !query && !tv;   // on a TV nobody can open a group
  const wrap = el("section", { class: "group" + (isCollapsed ? " collapsed" : "") });
  const label = group ? group.name || "(unnamed)" : "Ungrouped";
  const toggle = el(arranging() || tv ? "span" : "button", { class: "group-toggle", "aria-expanded": String(!isCollapsed) },
    el("span", { class: "chev", "aria-hidden": "true" }, "▾"), label, el("span", { class: "count" }, String(items.length)));
  const flip = () => {
    if (collapsed.has(key)) collapsed.delete(key); else collapsed.add(key);
    pref.set("collapsed", [...collapsed]);
    render();
  };
  if (arranging()) pressable(toggle, flip); else if (!tv) toggle.addEventListener("click", flip);
  if (!group) toggle.draggable = false;
  const head = el("h2", {}, toggle);
  if (!group && !state.groups.length) head.hidden = true;   // without groups a title makes no sense
  wrap.append(head);
  if (!isCollapsed) {
    const cards = el("div", { class: "cards" }, ...items.map(cardNode));
    if (!items.length) cards.append(el("span", { class: "empty" }, arranging() ? "Drag cards here" : "Empty"));
    wrap.append(cards);
  }
  if (arranging()) editableGroup(wrap, head, toggle, group, col);
  return wrap;
}

function columnNode() {
  return el("div", { class: "column" });
}

// First start: choose what to read; the rest is asked in Settings (settings.js).
function welcomeNode() {
  return el("section", { class: "welcome" },
    el("h2", {}, "Where are your sites?"),
    el("p", {}, "Choose the reverse proxy you use. The dashboard reads its sites and makes a card for each one. It never changes the proxy."),
    el("div", { class: "kinds" }, ...kindButtons((kind) => openSettings(kind))),
    ...(state.password_set ? [] : [el("h3", {}, "Protect this page (optional)"), passwordForm()]));
}

let pressed = false, late = false;
document.addEventListener("pointerdown", () => { pressed = true; }, true);
for (const name of ["pointerup", "pointercancel"]) {
  document.addEventListener(name, () => {
    pressed = false;
    if (late) setTimeout(() => { late = false; render(); });   // after the click
  }, true);
}

function render() {
  if (!state || document.body.classList.contains("locked")) return;   // nothing is drawn over the login page
  // Do not rebuild the page during a drag or between a press and its click: the click would be lost.
  if (dragId || dragGroup) return;
  if (pressed) { late = true; return; }
  if (!state.configured) {
    setStatus("Not connected yet · v" + state.version, true);
  } else if (state.error) {
    setStatus("Could not read the sites: " + state.error + " (showing the last data)", true);
  } else {
    setStatus("Connected · v" + state.version);
  }
  // Rebuild the DOM only when something visible changed; otherwise every refresh would flicker.
  const signature = JSON.stringify([state.configured, state.password_set, state.items, state.groups, state.columns, health, query, editing, preview, tv, [...collapsed]]);
  if (signature === lastSignature) return;
  lastSignature = signature;
  $("btn-edit").hidden = !state.configured && !editing;
  $("search").style.visibility = state.configured ? "" : "hidden";   // keeps its place in the header
  if (!state.configured && !editing) {
    $("main").style.setProperty("--cols", 1);
    $("main").replaceChildren(welcomeNode());
    $("hidden-panel").hidden = true;
    return;
  }
  const q = tv ? "" : query.trim().toLowerCase();
  const matches = (i) => !q || (title(i) + " " + host(i) + " " + (i.upstream || "") + " " + (i.label || "")).toLowerCase().includes(q);
  const visible = state.items.filter((i) => !i.hidden && matches(i));
  if (tv) visible.sort((a, b) => isDown(b) - isDown(a));   // keeps the order otherwise
  const main = $("main");
  main.replaceChildren();
  main.classList.toggle("editing", arranging());
  // Columns place groups side by side. Without groups they would only leave most of the page empty.
  const plain = !state.groups.length && state.items.every((i) => !i.column);
  const cols = plain ? 1 : state.columns || 1;
  main.style.setProperty("--cols", cols);
  main.classList.toggle("multi", cols > 1);
  const columns = Array.from({ length: cols }, () => columnNode());
  columns.forEach((colNode, c) => {
    const loose = visible.filter((i) => !i.group && shownColumn(i) === c);
    if (loose.length || (!q && c === 0 && !state.groups.length)) colNode.append(groupNode(null, loose, c));
  });
  for (const g of state.groups) {
    const items = visible.filter((i) => i.group === g.id);
    if (items.length || !q) columns[shownColumn(g)].append(groupNode(g, items));
  }
  main.append(...columns);
  if (q && !visible.length) main.append(el("p", { class: "empty" }, "No results for \"" + query + "\""));

  const hidden = state.items.filter((i) => i.hidden);
  $("hidden-panel").hidden = !(arranging() && hidden.length);
  $("hidden-list").replaceChildren(...hidden.map((it) => el("span", { class: "chip" }, title(it),
    el("button", { type: "button", "aria-label": "Show " + title(it), onclick: () => update(it.id, { hidden: false }) }, "Show"))));
  if (state.items.length) entered = true;
  $("btn-edit").textContent = editing ? "Done" : "Edit";
  $("btn-edit").classList.toggle("primary", editing);
  markSelected();
  showEditBar();
  tvSummary();
  if (tv) fitTv();
}

// Saves the full layout. While editing, changes stay on this page until Done (edit.js).
// One save at a time: each one is based on the revision returned by the previous one.
let saving = Promise.resolve();
function save() {
  if (editing) {
    unsaved = true;
    render();
    return Promise.resolve();
  }
  saves++;
  saving = saving.then(saveNow);
  return saving;
}

async function saveNow() {
  const layout = {
    rev: state.rev,
    columns: state.columns || 1,
    groups: state.groups,
    items: state.items.map((i) => ({
      id: i.id, group: i.group, column: i.column || 0, hidden: i.hidden, title: i.custom_title, icon: i.icon || "", link: i.custom_link || "", label: i.label, url: i.url,
    })),
  };
  try {
    state.rev = (await api("PUT", "/api/layout", layout)).rev;
  } catch (e) {
    if (e.status === 409) {
      if (editing) return keepOrReload();
      const old = state;
      await load();
      if (state !== old) setStatus("The layout was changed on another device. It was reloaded: repeat your last change.", true);
      return false;
    }
    setStatus("Save failed: " + e.message, true);
    return false;
  }
  render();
  return true;
}

// The column where something is shown: a chosen column beyond the current number goes to the last one.
function shownColumn(x) {
  return Math.min(x.column || 0, (state.columns || 1) - 1);
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && !editing) load();
  else clearTimeout(timer);
});

$("search").addEventListener("input", (e) => { query = e.target.value; render(); });
$("search").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { const first = document.querySelector("#main a.card"); if (first) first.click(); }
  if (e.key === "Escape") { e.target.value = ""; query = ""; render(); e.target.blur(); }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) { e.preventDefault(); $("search").focus(); }
});
$("btn-theme").addEventListener("click", () => {
  const order = ["auto", "dark", "light"];
  pref.set("theme", order[(order.indexOf(pref.get("theme", "auto")) + 1) % 3]);
  applyTheme();
});

$("btn-accent").addEventListener("click", () => {
  pref.set("accent", ACCENTS[(ACCENTS.indexOf(pref.get("accent", "indigo")) + 1) % ACCENTS.length]);
  applyAccent();
});
applyTheme();
applyAccent();
tickClock();
setInterval(tickClock, 10000);
document.addEventListener("DOMContentLoaded", () => load());   // after settings.js, which the first render needs
