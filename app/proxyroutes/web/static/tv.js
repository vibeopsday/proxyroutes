"use strict";
// TV mode: the same groups and columns, as large as the screen allows, with what does not answer first.
let tv = false;
const isDown = (it) => it.available && health[it.id] && health[it.id].up === false;

function tvSummary() {
  const shown = state.items.filter((i) => !i.hidden && i.available);
  const down = shown.filter(isDown).length, up = shown.filter((i) => health[i.id] && health[i.id].up).length;
  $("summary").replaceChildren(...(down ? [el("span", { class: "bad" }, down + " down")] : []), ...(up ? [el("span", {}, up + " up")] : []));
}

// The largest text with which everything fits without scrolling; below the minimum the page scrolls.
function fitTv() {
  const root = document.documentElement;
  if (!tv) return root.style.removeProperty("--tv");
  const smallest = 13;
  for (let size = Math.max(smallest, Math.round(window.innerHeight / 36)); size >= smallest; size -= 0.5) {
    root.style.setProperty("--tv", size + "px");
    if (root.scrollHeight <= window.innerHeight) return;
  }
}

function setTv(on) {
  if (tv === on || (on && (!state || document.body.classList.contains("locked")))) return;
  tv = on;
  document.body.classList.toggle("tv", on);
  $("btn-tv").title = on ? "Leave TV mode" : "TV mode";
  render();
  fitTv();
}

$("btn-tv").addEventListener("click", () => {
  setTv(!tv);
  // refused by some browsers: the mode works without the full screen too
  if (tv && document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
  else if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) setTv(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") setTv(false); });
window.addEventListener("resize", fitTv);
