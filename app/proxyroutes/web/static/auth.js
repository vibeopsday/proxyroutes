"use strict";
// Optional password: login page, and setting or changing it. Uses the helpers in app.js.
function field(name, label, complete) {
  const input = el("input", { type: "password", name, autocomplete: complete, required: "", maxlength: "200" });
  return el("label", {}, label + " ", input);
}

function authForm(fields, button, submit) {
  const msg = el("p", { class: "auth-msg", role: "alert" });
  const send = el("button", { type: "submit", class: "primary" }, button);
  const node = el("form", { class: "auth" }, ...fields, msg, el("div", { class: "row" }, send));
  node.addEventListener("submit", async (e) => {
    e.preventDefault();
    send.disabled = true;
    msg.textContent = "";
    try {
      await submit(Object.fromEntries(new FormData(node)));
    } catch (err) {
      msg.textContent = err.message;
    } finally {
      send.disabled = false;
    }
  });
  return node;
}

function showLogin() {
  clearTimeout(timer);
  if (document.body.classList.contains("locked")) return;
  document.body.classList.add("locked");
  setTv(false);
  editing = preview = unsaved = false;
  select(null);
  showEditBar();
  // logged out: the sites are not kept in the page either
  state = original = null;
  health = {};
  $("panel").replaceChildren();
  $("hidden-list").replaceChildren();
  $("summary").replaceChildren();
  if ($("settings").open) $("settings").close();
  $("hidden-panel").hidden = true;
  lastSignature = "";
  setStatus("Locked", true);
  $("main").style.setProperty("--cols", 1);
  $("main").replaceChildren(el("section", { class: "welcome" }, el("h2", {}, "Log in"),
    authForm([field("password", "Password", "current-password")], "Log in", async (values) => {
      await api("PUT", "/api/login", values);
      document.body.classList.remove("locked");
      await load();
    })));
  $("main").querySelector("input").focus();
}

// First password: on the first page and in Settings.
function passwordForm() {
  return authForm([field("new", "New password (at least 8 characters)", "new-password")], "Set password", async (values) => {
    await api("PUT", "/api/password", values);
    if ($("settings").open) $("settings").close();
    await load();
  });
}

function changeForm() {
  const form = authForm([el("div", { class: "pair" }, field("current", "Current password", "current-password"),
    field("new", "New password (at least 8 characters)", "new-password"))], "Change password", async (values) => {
    await api("PUT", "/api/password", values);
    $("settings").close();
    await load();
  });
  const msg = form.querySelector(".auth-msg");
  const remove = el("button", { type: "button", onclick: async () => {
    const current = form.elements.current;
    if (!current.reportValidity()) return;
    try {
      await api("PUT", "/api/password", { current: current.value, new: "" });
      $("settings").close();
      await load();
    } catch (err) {
      msg.textContent = err.message;
    }
  } }, "Remove password");
  const logout = el("button", { type: "button", onclick: async () => {
    await api("PUT", "/api/logout", {});
    showLogin();
  } }, "Log out on all devices");
  form.querySelector(".row").prepend(logout, remove);
  return form;
}

// The password row of Settings > Page; the fields appear when asked for.
function passwordSettings(isSet) {
  const box = el("div", { hidden: "" }, isSet ? changeForm() : passwordForm());
  const open = el("button", { type: "button", "aria-expanded": "false", "aria-label": isSet ? "Change password" : "Set a password", onclick: () => {
    box.hidden = !box.hidden;
    open.setAttribute("aria-expanded", String(!box.hidden));
    if (box.hidden) return;
    box.scrollIntoView({ block: "nearest" });
    box.querySelector("input").focus();
  } }, isSet ? "Change…" : "Set…");
  return [settingRow("Password", isSet ? "Set. Each device stays logged in for 30 days" : "Not set: anyone who can open this page can change it", open), box];
}

function showTab(name) {
  for (const [tab, panel] of [["source", "settings-form"], ["page", "page-box"]]) {
    $("tab-" + tab).setAttribute("aria-selected", String(tab === name));
    $(panel).hidden = tab !== name;
  }
}
$("tab-source").addEventListener("click", () => showTab("source"));
$("tab-page").addEventListener("click", () => showTab("page"));
$("page-close").addEventListener("click", () => $("settings").close());
