"use strict";
/* Charts for measured results. Each chart has one axis per side and a table next to it. */

const INK = { finish: "#2a78d6", restart: "#eb6834", waiting: "#2a78d6" };
const AREA = { width: 900, height: 260, left: 70, right: 150, top: 18, bottom: 40 };

const plain = value => value >= 100 ? Math.round(value).toLocaleString("en-US") : value >= 1 ? value.toFixed(1) : value.toPrecision(2);

/* A line chart with direct labels, a hover line and a tooltip. */
function lineChart(title, xName, yName, series, xs) {
  const box = shape("svg", { viewBox: `0 0 ${AREA.width} ${AREA.height}`, class: "chart", role: "img", "aria-label": title });
  const most = Math.max(...series.flatMap(s => s.values)) || 1, last = xs.at(-1) || 1;
  const x = value => AREA.left + value / last * (AREA.width - AREA.left - AREA.right);
  const y = value => AREA.height - AREA.bottom - value / most * (AREA.height - AREA.top - AREA.bottom);
  const write = (text, attributes) => { shape("text", attributes, box).textContent = text; };
  for (const share of [0, 0.5, 1]) {
    shape("line", { x1: AREA.left, x2: AREA.width - AREA.right, y1: y(most * share), y2: y(most * share), class: "axis" }, box);
    write(plain(most * share), { x: AREA.left - 8, y: y(most * share) + 4, "text-anchor": "end" });
    write(plain(last * share), { x: x(last * share), y: AREA.height - 22, "text-anchor": "middle" });
  }
  write(xName, { x: (AREA.left + AREA.width - AREA.right) / 2, y: AREA.height - 5, "text-anchor": "middle" });
  write(yName, { x: 4, y: 12 });
  const ends = [];
  for (const one of series) {
    shape("path", { d: xs.map((value, i) => `${i ? "L" : "M"}${x(value).toFixed(1)} ${y(one.values[i]).toFixed(1)}`).join(""),
      fill: "none", stroke: one.color, "stroke-width": 2 }, box);
    let place = y(one.values.at(-1)) + 4;
    while (ends.some(other => Math.abs(other - place) < 15)) place -= 15;
    ends.push(place);
    shape("line", { x1: AREA.width - AREA.right + 6, x2: AREA.width - AREA.right + 20, y1: place - 4, y2: place - 4, stroke: one.color, "stroke-width": 2 }, box);
    write(one.name, { x: AREA.width - AREA.right + 25, y: place });
  }
  const cursor = shape("line", { y1: AREA.top, y2: AREA.height - AREA.bottom, stroke: "#8b97a3", visibility: "hidden" }, box);
  const tip = make("p", { class: "hint", text: "Move over the chart to read the values." });
  box.addEventListener("pointermove", event => {
    const frame = box.getBoundingClientRect(), at = (event.clientX - frame.left) / frame.width * AREA.width;
    let near = 0;
    xs.forEach((value, i) => { if (Math.abs(x(value) - at) < Math.abs(x(xs[near]) - at)) near = i; });
    for (const end of ["x1", "x2"]) cursor.setAttribute(end, x(xs[near]));
    cursor.setAttribute("visibility", "visible");
    tip.textContent = `${xName} ${xs[near].toLocaleString("en-US")}: ` + series.map(s => `${s.name} ${plain(s.values[near])}`).join(", ");
  });
  return make("div", {}, box, tip);
}

/* --- Strategy E --- */
function drawTrace(saved) {
  return [make("p", { text: saved.note }), ...saved.traces.map(one => {
    const rows = one.batches, done = rows.map(row => row.done);
    const switched = rows.at(-1).decision === "switch";
    const head = ["Batch", "Done", "Waiting", "Finish, ms", "Restart, ms"].map(text => ({ text, number: true }));
    return make("div", { class: "card" }, make("h3", { text: one.title }),
      make("p", { text: `${switched ? `Switched to a full rebuild at batch ${rows.at(-1).batch}.` : "Kept going until the queue was empty."} `
        + `Total ${plain(one.total_ms)} ms, with every discarded step included. On the same change A took ${plain(one.a_ms)} ms and B took ${plain(one.b_ms)} ms.` }),
      lineChart(`${one.title}: predicted cost of finishing and of restarting`, "records done", "predicted ms",
        [{ name: "Finish", color: INK.finish, values: rows.map(row => row.remaining_ns / 1e6) },
         { name: "Restart in full", color: INK.restart, values: rows.map(row => row.restart_ns / 1e6) }], done),
      lineChart(`${one.title}: records waiting in the queue`, "records done", "records waiting",
        [{ name: "Waiting", color: INK.waiting, values: rows.map(row => row.frontier) }], done),
      make("details", {}, make("summary", { text: "Every logged batch" }), table([...head, "Decision"],
        rows.map(row => [row.batch, row.done, row.frontier, (row.remaining_ns / 1e6).toFixed(2), (row.restart_ns / 1e6).toFixed(2), row.decision]))));
  })];
}

/* --- Measured comparison --- */
function drawBenchmark(saved) {
  const parts = [make("p", { text: saved.title }), ...saved.notes.map(text => make("p", { text }))];
  for (const section of saved.sections) {
    parts.push(make("h3", { text: section.title }), table(section.columns.map(column => ({ text: column.text, number: column.number })),
      section.rows.map(row => section.columns.map(column => row[column.key]))));
  }
  return parts;
}
