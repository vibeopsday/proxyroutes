"use strict";
// Edit mode: the page keeps its look and place. Cards and groups are dragged, or changed in a panel that floats
// over the page. Uses the state and helpers in app.js; every change goes through save().
let unsaved = false;    // changes made since Edit, not saved yet
let original = null;    // the state when Edit was pressed, for Cancel
let selected = null;    // {kind: "card" | "group", id} shown in the panel

const findCard = (id) => state.items.find((i) => i.id === id);
const findGroup = (id) => state.groups.find((g) => g.id === id);

// --- changes of the layout ---
function move(id, group, refId, after = false, column = 0) {
  if (!id || id === refId) return;
  const idx = state.items.findIndex((i) => i.id === id);
  const [item] = state.items.splice(idx, 1);
  item.group = group;
  if (!group) item.column = column;   // the column only matters for ungrouped cards
  const at = refId ? state.items.findIndex((i) => i.id === refId) + (after ? 1 : 0) : state.items.length;
  state.items.splice(at, 0, item);
  save();
}

function moveGroup(id, column, refId, after = false) {
  if (!id || id === refId) return;
  const [g] = state.groups.splice(state.groups.findIndex((x) => x.id === id), 1);
  g.column = column;
  // order within a column = order in the list; insert before/after the target or at the end
  const at = refId ? state.groups.findIndex((x) => x.id === refId) + (after ? 1 : 0) : state.groups.length;
  state.groups.splice(at, 0, g);
  save();
}

// Swap places with the visible neighbour; the way to move things without dragging.
function swap(list, peers, item, dir) {
  const peer = peers[peers.indexOf(item) + dir];
  if (!peer) return;
  const a = list.indexOf(item), b = list.indexOf(peer);
  [list[a], list[b]] = [list[b], list[a]];
  save().then(reveal);
}

function shiftCard(id, dir) {
  const it = findCard(id);
  const same = (i) => !i.hidden && i.group === it.group && (it.group || shownColumn(i) === shownColumn(it));
  swap(state.items, state.items.filter(same), it, dir);
}

function shiftGroup(id, dir) {
  const g = findGroup(id);
  swap(state.groups, state.groups.filter((x) => shownColumn(x) === shownColumn(g)), g, dir);
}

function update(id, patch) {
  Object.assign(findCard(id), patch);
  save();
}

// A new group goes to the emptiest column; the panel opens with its name and column.
function addGroup() {
  const id = "g" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  const heights = [...document.querySelectorAll("#main .column")].map((c) => c.querySelectorAll(".card, .group").length);
  state.groups.push({ id, name: "New group", column: heights.indexOf(Math.min(...heights)) });
  save();
  select("group", id);
  $("panel").querySelector("input").select();
}

async function removeGroup(id) {
  if (!await ask("Delete this group?", "Its cards stay, ungrouped.", [["Keep it", false], ["Delete group", true]])) return;
  const column = findGroup(id).column || 0;
  state.groups = state.groups.filter((g) => g.id !== id);
  state.items.forEach((i) => { if (i.group === id) { i.group = null; i.column = column; } });
  save();
}

// --- the panel ---
function selectedNode() {
  return selected && document.querySelector(`#main [data-${selected.kind}="${CSS.escape(selected.id)}"]`);
}

function reveal() {
  const node = selectedNode();
  if (node) node.scrollIntoView({ block: "nearest" });
}

// After each drawing of the page: mark what the panel shows; close it if that is gone.
function markSelected() {
  document.querySelectorAll(".selected").forEach((n) => n.classList.remove("selected"));
  if (!selected) return;
  const exists = selected.kind === "card" ? findCard(selected.id) && !findCard(selected.id).hidden : findGroup(selected.id);
  if (!arranging() || !exists) return select(null);
  const node = selectedNode();
  if (node) node.classList.add("selected");
}

function select(kind, id) {
  const again = kind && selected && selected.kind === kind && selected.id === id;
  selected = kind && !again ? { kind, id } : null;
  $("panel").hidden = !selected;
  markSelected();
  if (!selected) return;
  const node = selectedNode();
  if (node) {
    // on the side that leaves the chosen card visible
    const r = node.getBoundingClientRect();
    $("panel").classList.toggle("left", r.right > window.innerWidth - 340 && r.left > 340);
  }
  showPanel();
  reveal();
}

function textInput(name, label, value, props, change) {
  const input = el("input", { name, value, autocomplete: "off", ...props });
  input.addEventListener("input", () => input.setCustomValidity(""));
  input.addEventListener("change", () => {
    const problem = change(input.value.trim());
    input.setCustomValidity(problem || "");
    if (problem) input.reportValidity();
    else showHead();
  });
  return el("label", {}, label, input);
}

function selectInput(name, label, options, value, change) {
  const node = el("select", { name }, ...options.map(([v, text]) => el("option", { value: v }, text)));
  node.value = String(value);
  node.addEventListener("change", () => { change(node.value); showPanel(); save().then(reveal); });
  return el("label", {}, label, node);
}

const columnInput = (thing) => selectInput("column", "Column", Array.from({ length: state.columns }, (_, i) => [String(i), String(i + 1)]),
  shownColumn(thing), (v) => { thing.column = Number(v); });
const panelButton = (text, onclick) => el("button", { type: "button", onclick }, text);

function showHead() {
  const it = selected.kind === "card" ? findCard(selected.id) : null;
  $("panel").querySelector(".about-it").replaceChildren(...(it
    ? [avatarNode(it), el("span", { class: "text" }, el("b", { class: "title" }, title(it)), el("span", { class: "host" }, subtitle(it)))]
    : [el("b", { class: "title" }, findGroup(selected.id).name || "(unnamed)")]));
}

function cardFields(it) {
  const id = it.id;
  return [
    textInput("title", "Name", it.custom_title || "", { placeholder: shortName(it), maxlength: "200" },
      (v) => update(id, { custom_title: v === shortName(it) ? "" : v })),
    el("div", { class: "pair" },
      textInput("icon", "Icon (one emoji)", it.icon || "", { placeholder: "Automatic" }, (v) => update(id, { icon: [...v].slice(0, 2).join("") })),
      selectInput("group", "Group", [["", "Ungrouped"], ...state.groups.map((g) => [g.id, g.name || "(unnamed)"])], it.group || "",
        (v) => { findCard(id).group = v || null; }),
      ...(!it.group && state.columns > 1 ? [columnInput(it)] : [])),
    textInput("link", "Opens", it.custom_link || "", { placeholder: it.url, inputmode: "url", maxlength: "2000" }, (v) => {
      if (v && !/^https?:\/\/\S+$/.test(v)) return "The address must start with http:// or https:// and contain no spaces";
      update(id, { custom_link: v === it.url ? "" : v });
    }),
    el("div", { class: "row" },
      panelButton("Earlier", () => shiftCard(id, -1)),
      panelButton("Later", () => shiftCard(id, 1)),
      el("span", { class: "gap" }),
      it.available
        ? panelButton("Hide card", () => update(id, { hidden: true }))
        : panelButton("Remove card", () => { state.items = state.items.filter((i) => i.id !== id); save(); })),
  ];
}

function groupFields(g) {
  const id = g.id;
  return [
    textInput("title", "Name", g.name, { maxlength: "200" }, (v) => { findGroup(id).name = v; save(); }),
    ...(state.columns > 1 ? [columnInput(g)] : []),
    el("div", { class: "row" },
      panelButton("Up", () => shiftGroup(id, -1)),
      panelButton("Down", () => shiftGroup(id, 1)),
      el("span", { class: "gap" }),
      panelButton("Delete group", () => removeGroup(id))),
  ];
}

function showPanel() {
  const focused = $("panel").contains(document.activeElement) && document.activeElement.name;
  const thing = selected.kind === "card" ? findCard(selected.id) : findGroup(selected.id);
  $("panel").replaceChildren(
    el("div", { class: "panel-head" }, el("div", { class: "about-it" }),
      el("button", { type: "button", "aria-label": "Close", onclick: () => select(null) }, "✕")),
    ...(selected.kind === "card" ? cardFields(thing) : groupFields(thing)));
  showHead();
  if (focused) { const same = $("panel").querySelector(`[name="${focused}"]`); if (same) same.focus(); }
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && selected && !document.querySelector("dialog[open]")) select(null);
});

// --- entering and leaving ---
// A question in the page's own window; answers with the value of the pressed button, or undefined after Escape.
function ask(title, text, buttons) {
  $("ask-title").textContent = title;
  $("ask-text").textContent = text;
  return new Promise((resolve) => {
    let answer;
    $("ask-buttons").replaceChildren(...buttons.map(([label, value], i) => el("button", {
      type: "button", class: i === buttons.length - 1 ? "primary" : "", onclick: () => { answer = value; $("ask").close(); },
    }, label)));
    $("ask").onclose = () => resolve(answer);
    $("ask").showModal();
  });
}

// Someone saved another layout since Edit was pressed: never overwritten without asking.
async function keepOrReload() {
  const mine = await ask("The page was changed on another device", "Save your version over it, or drop your changes and load the other one?",
    [["Load the other one", false], ["Save mine", true]]);
  if (mine === undefined) return false;
  if (!mine) { leaveEdit(); await load(); return false; }
  try {
    state.rev = (await api("GET", "/api/state")).rev;
  } catch (e) {
    setStatus("Save failed: " + e.message, true);
    return false;
  }
  return saveNow();
}

function startEdit() {
  original = structuredClone(state);
  editing = true;
  clearTimeout(timer);
  render();
}

function leaveEdit() {
  editing = preview = unsaved = false;
  original = null;
  render();
}

async function done() {
  $("btn-edit").disabled = true;   // one save at a time
  saves++;
  const saved = !unsaved || await saveNow();
  $("btn-edit").disabled = false;
  if (!saved || !editing) return;
  leaveEdit();
  load();
}

async function cancelEdit() {
  if (unsaved && !await ask("Drop your changes?", "The page goes back to how it was before Edit.", [["Keep editing", false], ["Drop changes", true]])) return;
  state = original;
  leaveEdit();
  load();
}

function showEditBar() {
  $("edit-bar").hidden = !editing;
  $("btn-tv").disabled = $("btn-settings").disabled = editing;
  if (!editing) return;
  $("edit-bar").classList.toggle("previewing", preview);
  $("btn-preview").textContent = preview ? "Back to editing" : "Preview";
  $("edit-columns").replaceChildren(...[1, 2, 3, 4].map((n) => el("button", {
    type: "button", "aria-pressed": String(n === (state.columns || 1)), "aria-label": n + (n > 1 ? " columns" : " column"),
    onclick: () => { state.columns = n; save(); $("edit-columns").children[n - 1].focus(); },
  }, String(n))));
}

$("btn-edit").addEventListener("click", () => { if (editing) done(); else startEdit(); });
$("btn-add-group").addEventListener("click", addGroup);
$("btn-preview").addEventListener("click", () => { preview = !preview; render(); });
$("btn-cancel").addEventListener("click", cancelEdit);
window.addEventListener("beforeunload", (e) => { if (unsaved) e.preventDefault(); });
