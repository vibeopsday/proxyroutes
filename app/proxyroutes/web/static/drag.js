"use strict";
// Dragging cards and groups in edit mode. Uses move() and moveGroup() from edit.js.
let dragId = null;      // card being dragged
let dragGroup = null;   // group being dragged

function clearDropMarks() {
  document.querySelectorAll(".below, .drop-before, .drop-after, .drop-target, .gdrop-before, .gdrop-after")
    .forEach((n) => n.classList.remove("below", "drop-before", "drop-after", "drop-target", "gdrop-before", "gdrop-after"));
}

// Cards one under another: the lower half means after. Side by side: the right half.
const inColumn = (node) => getComputedStyle(node.parentNode).gridTemplateColumns.split(" ").length === 1;
function dropAfter(e, node) {
  const r = node.getBoundingClientRect();
  return inColumn(node) ? e.clientY > r.top + r.height / 2 : e.clientX > r.left + r.width / 2;
}

function groupAfter(e, node) {
  const r = node.getBoundingClientRect();
  return e.clientY > r.top + r.height / 2;
}

function dragOver(e, node, mark) {
  e.preventDefault();
  e.stopPropagation();
  e.dataTransfer.dropEffect = "move";
  clearDropMarks();
  node.classList.add(...mark.split(" "));
}

function dropped(e) {
  e.preventDefault();
  e.stopPropagation();
  clearDropMarks();
  const ids = [dragId, dragGroup];
  dragId = dragGroup = null;
  return ids;
}

function startDrag(e, node, text) {
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", text);   // required in Firefox for the drag to start
  requestAnimationFrame(() => node.classList.add("dragging"));
}

function endDrag(node) {
  dragId = dragGroup = null;
  pressed = false;
  clearDropMarks();
  node.classList.remove("dragging");
  render();   // skipped while dragging
}

// A span or div that acts as a button: Firefox does not drag real buttons.
function pressable(node, press) {
  node.setAttribute("role", "button");
  node.tabIndex = 0;
  node.draggable = true;
  node.addEventListener("click", press);
  node.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); press(); } });
}

function editableCard(node, it) {
  node.dataset.card = it.id;
  pressable(node, () => select("card", it.id));
  node.addEventListener("dragstart", (e) => { dragId = it.id; startDrag(e, node, it.id); });
  node.addEventListener("dragend", () => endDrag(node));
  node.addEventListener("dragover", (e) => {
    if (dragId) dragOver(e, node, (inColumn(node) ? "below " : "") + (dropAfter(e, node) ? "drop-after" : "drop-before"));
  });
  node.addEventListener("drop", (e) => {
    if (!dragId) return;
    const after = dropAfter(e, node);
    move(dropped(e)[0], it.group, it.id, after, it.column || 0);
  });
}

function editableGroup(wrap, head, toggle, group, col) {
  if (group) {
    wrap.dataset.group = group.id;
    head.append(el("button", { type: "button", class: "more", "aria-label": "Change group " + group.name, onclick: () => select("group", group.id) }, "⋯"));
    toggle.addEventListener("dragstart", (e) => {
      dragGroup = group.id;
      e.dataTransfer.setDragImage(wrap, 24, 16);
      startDrag(e, wrap, "group:" + group.id);
    });
    toggle.addEventListener("dragend", () => endDrag(wrap));
  }
  const overGroup = () => dragGroup && group && dragGroup !== group.id;
  wrap.addEventListener("dragover", (e) => {
    if (dragId) dragOver(e, wrap, "drop-target");
    else if (overGroup()) dragOver(e, wrap, groupAfter(e, wrap) ? "gdrop-after" : "gdrop-before");
  });
  wrap.addEventListener("drop", (e) => {
    if (dragId) move(dropped(e)[0], group ? group.id : null, null, false, col);   // on the free area: at the end
    else if (overGroup()) {
      const after = groupAfter(e, wrap);
      moveGroup(dropped(e)[1], group.column || 0, group.id, after);
    }
  });
}

// Dropping outside a group/card (gap between columns, margins, below a column, header) goes to the
// column closest to the cursor. The precise card and group handlers take priority.
function nearestColumn(x, y) {
  const rects = [...document.querySelectorAll("#main .column")].map((c) => c.getBoundingClientRect());
  // side-by-side columns: only the horizontal position matters; stacked (mobile): only the vertical one
  const stacked = rects.length > 1 && rects[0].left === rects[1].left;
  let best = 0, bestDist = Infinity;
  rects.forEach((r, i) => {
    const d = stacked ? Math.max(r.top - y, 0, y - r.bottom) : Math.max(r.left - x, 0, x - r.right);
    if (d < bestDist) { bestDist = d; best = i; }
  });
  return best;
}

document.addEventListener("dragover", (e) => {
  if (!dragId && !dragGroup) return;
  const column = document.querySelectorAll("#main .column")[nearestColumn(e.clientX, e.clientY)];
  if (column) dragOver(e, column, "drop-target");
});

document.addEventListener("drop", (e) => {
  if (!dragId && !dragGroup) return;
  const column = nearestColumn(e.clientX, e.clientY);
  const [card, group] = dropped(e);
  if (group) moveGroup(group, column, null);          // group: at the end of the column
  else move(card, null, null, false, column);         // card: ungrouped, in that column
});
