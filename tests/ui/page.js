// Helpers for check_ui.py. The page is opened in a frame with the size of the tested screen, so its media queries
// see that size; a headless window cannot be made as narrow as a phone.
window.ui = {
  async open(width, height, theme) {
    document.body.replaceChildren();
    document.body.style.margin = 0;
    localStorage.clear();
    localStorage.setItem("theme", JSON.stringify(theme));
    const frame = document.createElement("iframe");
    frame.style.cssText = `border:0;width:${width}px;height:${height}px`;
    frame.src = "/";
    document.body.append(frame);
    await new Promise((r) => { frame.onload = r; });
    this.win = frame.contentWindow;
    this.doc = frame.contentDocument;
    this.errors = [];
    this.win.addEventListener("error", (e) => this.errors.push(e.message || "resource error"));
    this.win.addEventListener("unhandledrejection", (e) => this.errors.push(String(e.reason)));
    await this.until(() => this.doc.querySelector(".card, .welcome"));
  },
  async until(test) {
    for (let i = 0; i < 200; i++) {
      if (test()) return;
      await new Promise((r) => setTimeout(r, 25));
    }
    throw new Error("waited too long for " + test);
  },
  $(selector) { return this.doc.querySelector(selector); },
  rect(selector) {
    const r = this.$(selector).getBoundingClientRect();
    return [r.left, r.top, r.width, r.height].map(Math.round);
  },
  // Where everything on the page is: the buttons of the header, the group titles and the cards.
  places() {
    const scrolled = this.win.scrollY;
    this.win.scrollTo(0, 0);   // a scroll position is fractional: measured from the top, nothing is rounded twice
    const all = {}, add = (key, n) => {
      const r = n.getBoundingClientRect();
      all[key] = [r.left, r.top, r.width, r.height].map(Math.round).join(",");
    };
    for (const n of this.doc.querySelectorAll("header *[id], .brand")) if (this.shown(n) && n.id !== "clock-time") add(n.id || "brand", n);
    for (const n of this.doc.querySelectorAll("#main .card")) add("card " + n.querySelector(".title").textContent, n);
    for (const n of this.doc.querySelectorAll("#main .count")) add("group " + n.parentNode.textContent, n);
    this.win.scrollTo(0, scrolled);
    return all;
  },
  card(name) { return [...this.doc.querySelectorAll("#main .card")].find((n) => n.querySelector(".title").textContent === name); },
  names(selector) { return [...this.doc.querySelectorAll(selector)].map((n) => n.textContent); },
  press(text, inside = "body") {
    const b = [...this.doc.querySelectorAll(inside + " button")].find((n) => this.shown(n) && n.textContent === text);
    if (!b) throw new Error("no button " + text);
    b.click();
  },
  fill(name, value) {
    const input = this.$(`#panel [name="${name}"]`);
    input.value = value;
    input.dispatchEvent(new this.win.Event("change", { bubbles: true }));
  },
  drag(from, to, x, y) {
    const data = new this.win.DataTransfer(), r = to.getBoundingClientRect();
    const send = (node, type) => node.dispatchEvent(new this.win.DragEvent(type, {
      bubbles: true, cancelable: true, dataTransfer: data, clientX: r.left + r.width * x, clientY: r.top + r.height * y }));
    send(from, "dragstart"); send(to, "dragover"); send(to, "drop"); send(from, "dragend");
  },
  covered(node) {
    const p = this.$("#panel").getBoundingClientRect(), r = node.getBoundingClientRect();
    return r.left < p.right && p.left < r.right && r.top < p.bottom && p.top < r.bottom;
  },
  shown(node) { return node.checkVisibility({ visibilityProperty: true }) && node.getBoundingClientRect().width > 0; },
  name(node) {
    const label = node.getAttribute("aria-label") || node.innerText || (node.labels && node.labels[0] && node.labels[0].innerText) || "";
    return label.trim().split("\n")[0] || node.id;
  },
  // Everything a person could trip over on this screen, as a list of sentences.
  audit() {
    const { doc, win } = this, found = [];
    const wide = doc.documentElement.scrollWidth - win.innerWidth;
    if (wide > 0) found.push(`the page scrolls sideways by ${wide}px`);
    const dialog = doc.querySelector("dialog[open]");
    const controls = [...(dialog || doc).querySelectorAll("button, a[href], input, select, textarea")].filter((n) => this.shown(n));
    const smallest = win.innerWidth <= 700 ? 36 : 24;   // 24 is the WCAG 2.2 minimum; fingers need more
    for (const n of controls) {
      const r = n.getBoundingClientRect(), who = `"${this.name(n)}"`;
      if (!this.name(n)) found.push(`a ${n.tagName} has no name for screen readers`);
      if (r.left < -1 || r.right > win.innerWidth + 1) found.push(`${who} is partly outside the screen`);
      if (n.type !== "checkbox" && (r.height < smallest || r.width < smallest)) found.push(`${who} is only ${Math.round(r.width)}x${Math.round(r.height)}px`);
      if (n.tagName === "BUTTON" && n.scrollWidth > n.clientWidth + 1) found.push(`the text of ${who} is cut`);
    }
    const date = this.$("#clock-date");
    if (this.shown(date) && !doc.body.classList.contains("tv") && date.getBoundingClientRect().height > 1.6 * parseFloat(win.getComputedStyle(date).fontSize)) found.push("the date takes two lines");
    if (!dialog) {
      const parts = controls.filter((n) => n.closest("header")).concat([...doc.querySelectorAll("#clock")].filter((n) => this.shown(n)));
      parts.forEach((a, i) => parts.slice(i + 1).forEach((b) => {
        const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
        if (x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1) found.push(`"${this.name(a)}" and "${this.name(b)}" overlap`);
      }));
    } else {
      const r = dialog.getBoundingClientRect();
      if (r.top < 0 || r.bottom > win.innerHeight || r.left < 0 || r.right > win.innerWidth) found.push("the window does not fit on the screen");
      const foot = [...dialog.querySelectorAll(".foot button, #ask-buttons button")].filter((n) => this.shown(n));
      if (!foot.length || foot.some((n) => n.getBoundingClientRect().bottom > r.bottom)) found.push("the buttons of the window are not visible");
    }
    return [...new Set(found)];
  },
  // The status and the bar of edit mode are fixed over the page: at its end they must leave the last card free.
  pillCovers() {
    this.win.scrollTo(0, 1e6);
    const fixed = ["#status", "#edit-bar"].map((s) => this.$(s)).filter((n) => this.shown(n)).map((n) => n.getBoundingClientRect());
    const hit = [...this.doc.querySelectorAll(".card, .chip")].filter((c) => {
      const r = c.getBoundingClientRect();
      return this.shown(c) && fixed.some((p) => r.left < p.right && p.left < r.right && r.top < p.bottom && p.top < r.bottom);
    }).map((c) => c.textContent);
    this.win.scrollTo(0, 0);
    return hit;
  },
  contrast(front, back) {
    const ctx = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
    const light = (color) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b] = [...ctx.getImageData(0, 0, 1, 1).data].map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [a, b] = [light(front), light(back)].sort((x, y) => y - x);
    return (a + 0.05) / (b + 0.05);
  },
};
