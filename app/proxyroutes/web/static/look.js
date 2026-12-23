"use strict";
// Appearance, in Settings > Page: every choice applies at once. Uses the helpers in app.js.
function applyCards() {
  document.body.classList.toggle("compact", pref.get("cards", "normal") === "compact");
  document.body.classList.toggle("no-address", !pref.get("address", true));
}

// One setting per row: name, short explanation, control.
function settingRow(label, about, control) {
  return el("div", { class: "setting" },
    el("span", {}, el("b", {}, label), ...(about ? [el("small", {}, about)] : [])), control);
}

function options(label, list, current, choose) {
  return el("div", { class: "options", role: "group", "aria-label": label }, ...list.map(([value, text, props]) => el("button", {
    type: "button", "aria-pressed": String(value === current), ...props, onclick: () => again(label, () => choose(value)),
  }, text)));
}

function onOff(label, current, choose) {
  return el("button", { type: "button", role: "switch", class: "switch", "aria-label": label, "aria-checked": String(current),
    onclick: () => again(label, () => choose(!current)) });
}

function again(label, change) {
  change();
  showLook();
  // the clicked button was replaced
  document.querySelector(`#look-box [aria-label="${label}"][role="switch"], #look-box [aria-label="${label}"] [aria-pressed="true"]`).focus();
}

function showLook() {
  const setPref = (name, apply) => (value) => { pref.set(name, value); apply(); };
  $("look-box").replaceChildren(
    settingRow("Columns", "Your groups side by side, on every device", options("Columns", [1, 2, 3, 4].map((n) => [n, String(n)]), state.columns || 1,
      (n) => { state.columns = n; save(); })),
    settingRow("Theme", "", options("Theme", [["auto", "Automatic"], ["dark", "Dark"], ["light", "Light"]], pref.get("theme", "auto"), setPref("theme", applyTheme))),
    settingRow("Color", "", options("Color", ACCENTS.map((name) => [name, "", { class: "swatch", "data-color": name, "aria-label": name, title: name }]),
      pref.get("accent", "indigo"), setPref("accent", applyAccent))),
    settingRow("Cards", "", options("Cards", [["normal", "Normal"], ["compact", "Compact"]], pref.get("cards", "normal"), setPref("cards", applyCards))),
    settingRow("Server address", "The line under the name", onOff("Server address", pref.get("address", true), setPref("address", applyCards))));
}

applyCards();
