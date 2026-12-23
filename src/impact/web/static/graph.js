"use strict";
/* The dependency graph: layered layout, pan, zoom and keyboard movement. No libraries. */

const SVG = "http://www.w3.org/2000/svg";
const BOX = { width: 190, height: 54, columnGap: 80, rowGap: 22 };

function shape(name, attributes, parent) {
  const item = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
  if (parent) parent.append(item);
  return item;
}

class Graph {
  constructor(svg, onSelect) {
    this.svg = svg;
    this.onSelect = onSelect;
    this.view = { x: 0, y: 0, scale: 1 };
    this.nodes = new Map();
    this.edges = new Map();
    this.connectPointer();
  }

  /* --- Data: neighborhoods are added on demand --- */
  clear() { this.nodes.clear(); this.edges.clear(); }

  add(part) {
    for (const node of part.nodes) this.nodes.set(node.id, node);
    for (const edge of part.edges) this.edges.set(edge.id, edge);
  }

  /* --- Layout: causes left, dependents right --- */
  layout() {
    const column = new Map([...this.nodes.keys()].map(id => [id, 0]));
    for (let pass = 0; pass < this.nodes.size; pass++) {
      let moved = false;
      for (const edge of this.edges.values()) {
        const wanted = column.get(edge.from) + 1;
        // A circle would push forever, so columns stop at the number of records.
        if (edge.from !== edge.to && column.get(edge.to) < wanted && wanted < this.nodes.size) {
          column.set(edge.to, wanted);
          moved = true;
        }
      }
      if (!moved) break;
    }
    // A record without causes moves next to its first dependent, so its line stays short.
    const caused = new Set([...this.edges.values()].map(edge => edge.to));
    for (const id of this.nodes.keys()) {
      const after = [...this.edges.values()].filter(edge => edge.from === id).map(edge => column.get(edge.to));
      if (!caused.has(id) && after.length) column.set(id, Math.min(...after) - 1);
    }
    const used = [...new Set(column.values())].sort((a, b) => a - b);
    const rows = used.map(number => [...column].filter(([, c]) => c === number).map(([id]) => id));
    const tallest = Math.max(...rows.map(ids => ids.length));
    const place = new Map();
    rows.forEach((ids, x) => {
      const middle = id => {
        const parents = [...this.edges.values()].filter(e => e.to === id && place.has(e.from));
        return parents.length ? parents.reduce((sum, e) => sum + place.get(e.from).y, 0) / parents.length : 0;
      };
      ids.map(id => [middle(id), id]).sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1]))
        .forEach(([, id], y) => place.set(id, {
          x: x * (BOX.width + BOX.columnGap),
          y: (y + (tallest - ids.length) / 2) * (BOX.height + BOX.rowGap) }));
    });
    this.place = place;
  }

  /* --- Drawing --- */
  draw(chosen) {
    const focused = document.activeElement?.dataset?.record;
    this.chosen = chosen;
    this.svg.replaceChildren();
    if (!this.nodes.size) return;
    this.layout();
    const marker = shape("marker", { id: "tip", viewBox: "0 0 8 8", refX: 8, refY: 4, markerWidth: 8,
      markerHeight: 8, orient: "auto" }, shape("defs", {}, this.svg));
    shape("path", { d: "M0 0L8 4L0 8z", fill: "#76828e" }, marker);
    this.layer = shape("g", {}, this.svg);
    for (const edge of this.edges.values()) this.drawEdge(edge);
    for (const node of this.nodes.values()) this.drawNode(node);
    this.move();
    if (focused) this.svg.querySelector(`[data-record="${CSS.escape(focused)}"]`)?.focus();
  }

  drawEdge(edge) {
    const from = this.place.get(edge.from), to = this.place.get(edge.to);
    if (!from || !to) return;
    const y1 = from.y + BOX.height / 2, y2 = to.y + BOX.height / 2;
    const back = to.x <= from.x;
    const x1 = from.x + (back ? BOX.width / 2 : BOX.width), x2 = to.x + (back ? BOX.width / 2 : 0);
    const bend = (x2 - x1) / 2;
    const d = back
      ? `M${x1} ${from.y + BOX.height}C${x1} ${from.y + 130} ${x2} ${to.y + 130} ${x2} ${to.y + BOX.height}`
      : `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
    const line = shape("path", { d, "marker-end": "url(#tip)",
      class: edge.policy === "PINNED" ? "edge pinned" : "edge" }, this.layer);
    shape("title", {}, line).textContent =
      `${edge.to} ${edge.type.replace("_", " ")} ${edge.from}, watches ${edge.fields ? edge.fields.join(", ") : "unknown fields"}`;
  }

  drawNode(node) {
    const spot = this.place.get(node.id), look = statusLook(node.status, node.unaffected);
    const [source, short] = [node.source, node.id.slice(node.source.length + 1)];
    const group = shape("g", { class: `node ${look.style}${node.id === this.chosen ? " chosen" : ""}`,
      transform: `translate(${spot.x} ${spot.y})`, tabindex: node.id === this.chosen ? 0 : -1,
      role: "button", "aria-label": `${short}, ${source}, ${look.word}`, "data-record": node.id }, this.layer);
    shape("rect", { width: BOX.width, height: BOX.height, rx: 5 }, group);
    const line = (y, text, name) => { shape("text", { x: 10, y, class: name }, group).textContent = text; };
    line(17, short.length > 24 ? short.slice(0, 23) + "." : short, "");
    line(32, source, "small");
    line(47, `${look.mark} ${look.word}`, "small");
    group.addEventListener("click", () => this.onSelect(node.id));
    group.addEventListener("keydown", event => this.key(event, node.id));
  }

  /* --- Keyboard: arrows go to the nearest record in that direction --- */
  key(event, id) {
    const way = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[event.key];
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); this.onSelect(id); return; }
    if (event.key === "+" || event.key === "=") { this.zoom(1.25); return; }
    if (event.key === "-") { this.zoom(0.8); return; }
    if (!way) return;
    event.preventDefault();
    const here = this.place.get(id);
    let best = null, least = Infinity;
    for (const [other, spot] of this.place) {
      const dx = spot.x - here.x, dy = spot.y - here.y;
      const along = dx * way[0] + dy * way[1], across = Math.abs(dx * way[1]) + Math.abs(dy * way[0]);
      if (along > 0 && along + 2 * across < least) { least = along + 2 * across; best = other; }
    }
    if (!best) return;
    const next = this.svg.querySelector(`[data-record="${CSS.escape(best)}"]`);
    for (const item of this.svg.querySelectorAll(".node")) item.setAttribute("tabindex", item === next ? 0 : -1);
    next.focus();
    this.show(best);
  }

  /* --- Pan and zoom --- */
  move() { this.layer?.setAttribute("transform", `translate(${this.view.x} ${this.view.y}) scale(${this.view.scale})`); }

  zoom(factor, x = this.svg.clientWidth / 2, y = this.svg.clientHeight / 2) {
    const scale = Math.min(3, Math.max(0.2, this.view.scale * factor));
    const change = scale / this.view.scale;
    this.view = { scale, x: x - (x - this.view.x) * change, y: y - (y - this.view.y) * change };
    this.move();
  }

  fit() {
    if (!this.nodes.size) return;
    const spots = [...this.place.values()];
    const width = Math.max(...spots.map(s => s.x)) + BOX.width, height = Math.max(...spots.map(s => s.y)) + BOX.height;
    const scale = Math.min(1.15, (this.svg.clientWidth - 24) / width, (this.svg.clientHeight - 24) / height);
    this.view = { scale, x: (this.svg.clientWidth - width * scale) / 2, y: (this.svg.clientHeight - height * scale) / 2 };
    this.move();
  }

  show(id) {
    const spot = this.place.get(id), { x, y, scale } = this.view;
    const left = spot.x * scale + x, top = spot.y * scale + y;
    const right = left + BOX.width * scale - this.svg.clientWidth, bottom = top + BOX.height * scale - this.svg.clientHeight;
    this.view.x += left < 0 ? 12 - left : right > 0 ? -right - 12 : 0;
    this.view.y += top < 0 ? 12 - top : bottom > 0 ? -bottom - 12 : 0;
    this.move();
  }

  connectPointer() {
    let start = null;
    this.svg.addEventListener("pointerdown", event => {
      if (!event.target.closest(".node")) start = { x: event.clientX - this.view.x, y: event.clientY - this.view.y };
    });
    window.addEventListener("pointermove", event => {
      if (!start) return;
      this.view.x = event.clientX - start.x;
      this.view.y = event.clientY - start.y;
      this.move();
    });
    window.addEventListener("pointerup", () => { start = null; });
    this.svg.addEventListener("wheel", event => {
      event.preventDefault();
      const box = this.svg.getBoundingClientRect();
      this.zoom(event.deltaY < 0 ? 1.12 : 0.89, event.clientX - box.left, event.clientY - box.top);
    }, { passive: false });
  }
}
